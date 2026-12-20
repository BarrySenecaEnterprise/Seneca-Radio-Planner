# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Seneca Enterprise Ltd. Part of Seneca Radio Planner; see LICENSE.
"""Wall materials and their RF loss.

Physics: ITU-R P.2040 (Table 3) gives each building material's electrical
properties as a function of frequency f (GHz):
    relative permittivity  eta' = a * f**b
    conductivity (S/m)     sigma = c * f**d
    eta'' = 17.98 * sigma / f
Transmission through a slab of thickness t at incidence angle theta uses the
P.2040 single-slab formulas (multiple internal reflections included), averaged
over TE/TM polarisation and over +/-10% thickness to smooth out the sharp
resonance nulls that real, imperfect walls do not show.

Walls are "assemblies": one or more layers plus an empirical extra loss (studs,
fixings, insulation, coatings) that the pure physics does not capture.
Materials the slab model cannot represent (metal, IRR coated glass) use an
empirical formula instead, with its source noted.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

C = 299_792_458.0

# ITU-R P.2040-3 Table 3: (a, b, c, d, f_min_GHz, f_max_GHz)
P2040 = {
    "concrete":     (5.24, 0.0, 0.0462, 0.7822, 1.0, 100.0),
    "brick":        (3.91, 0.0, 0.0238, 0.16,   1.0, 10.0),   # P.2040-3 may give 1-40 GHz: unverified, range unused
    "plasterboard": (2.73, 0.0, 0.0085, 0.9395, 1.0, 100.0),
    "wood":         (1.99, 0.0, 0.0047, 1.0718, 0.001, 100.0),
    "chipboard":    (2.58, 0.0, 0.0217, 0.78,   1.0, 100.0),
    "glass":        (6.31, 0.0, 0.0036, 1.3394, 0.1, 100.0),
}


def complex_permittivity(material: str, f_ghz: float) -> complex:
    a, b, c, d, fmin, fmax = P2040[material]
    eta_r = a * f_ghz ** b
    sigma = c * f_ghz ** d
    eta_i = 17.98 * sigma / f_ghz
    return complex(eta_r, -eta_i)


def slab_power_transmission(eta: complex, thickness_m: float, f_ghz: float,
                            theta_rad: np.ndarray) -> np.ndarray:
    """|T|^2 averaged over TE and TM, P.2040 single-slab model."""
    lam = C / (f_ghz * 1e9)
    sin2 = np.sin(theta_rad) ** 2
    cos_t = np.cos(theta_rad)
    root = np.sqrt(eta - sin2 + 0j)  # principal branch: Re>0, Im<=0 for lossy media
    r_te = (cos_t - root) / (cos_t + root)
    r_tm = (eta * cos_t - root) / (eta * cos_t + root)
    q = 2 * np.pi * thickness_m / lam * root
    e1 = np.exp(-1j * q)
    e2 = np.exp(-2j * q)
    out = 0.0
    for r in (r_te, r_tm):
        t = (1 - r ** 2) * e1 / (1 - r ** 2 * e2)
        out = out + np.abs(t) ** 2
    return out / 2


@dataclass
class Assembly:
    name: str
    layers: list = field(default_factory=list)   # [(material, thickness_m), ...]
    extra_db: float = 0.0                         # empirical add-on per crossing
    empirical: str | None = None                  # formula name, replaces layers
    note: str = ""
    solid: bool = False   # one homogeneous layer: use the thickness measured on the drawing

    def at_thickness(self, t: float | None) -> "Assembly":
        if not self.solid or t is None:
            return self
        mat = self.layers[0][0]
        return Assembly(f"{self.name}@{t*1000:.0f}mm", [(mat, t)], self.extra_db, None, self.note, True)

    def loss_db(self, f_ghz: float, theta_rad, max_incidence_deg: float = 80.0) -> np.ndarray:
        """Loss crossing this assembly at incidence theta (from the wall normal).

        Beyond max_incidence_deg the loss is held at its value there: at
        grazing angles the straight-ray slab model runs away to very large
        numbers that diffraction round wall ends would in reality limit. The
        cap is a tunable approximation; 80 deg leans pessimistic.
        """
        theta = np.clip(np.asarray(theta_rad, dtype=float), 0.0, math.radians(max_incidence_deg))
        if self.empirical:
            # empirical figures are angle-independent
            return EMPIRICAL[self.empirical](f_ghz) + self.extra_db + 0 * theta
        total = np.zeros_like(theta)
        for mat, t in self.layers:
            eta = complex_permittivity(mat, f_ghz)
            ts = t * np.linspace(0.9, 1.1, 9)
            p = np.mean([slab_power_transmission(eta, tt, f_ghz, theta) for tt in ts], axis=0)
            total = total - 10 * np.log10(np.maximum(p, 1e-12))
        return total + self.extra_db


EMPIRICAL = {
    # 3GPP TR 38.901 Table 7.4.3-1 (f in GHz)
    "3gpp_irr_glass": lambda f: 23 + 0.3 * f,
    # Solid metal (lift doors, steel fire doors, foil-backed board): effectively
    # opaque; a fixed high value stands in for leakage around edges.
    "metal": lambda f: 30.0,
}

# Default wall library. Thicknesses are typical UK construction; edit freely.
LIBRARY = {
    "plasterboard_stud": Assembly("plasterboard_stud", [("plasterboard", 0.0125), ("plasterboard", 0.0125)],
                                  extra_db=1.0, note="2x12.5mm board on metal studs; +1 dB studs/fixings"),
    "blockwork_100":     Assembly("blockwork_100", [("concrete", 0.100)], solid=True, note="100mm dense block (as concrete)"),
    "brick_102":         Assembly("brick_102", [("brick", 0.102)], solid=True, note="half-brick wall"),
    "brick_215":         Assembly("brick_215", [("brick", 0.215)], solid=True, note="one-brick wall"),
    "cavity_external":   Assembly("cavity_external", [("brick", 0.102), ("concrete", 0.100)],
                                  extra_db=1.0, note="brick + cavity + block; +1 dB insulation/ties"),
    "concrete_200":      Assembly("concrete_200", [("concrete", 0.200)], solid=True, note="reinforced core wall (rebar not modelled)"),
    "concrete_300":      Assembly("concrete_300", [("concrete", 0.300)], solid=True),
    "glass_partition":   Assembly("glass_partition", [("glass", 0.012)], note="12mm toughened clear glass"),
    "glazing_double":    Assembly("glazing_double", [("glass", 0.006), ("glass", 0.006)], note="clear double glazing"),
    "glazing_irr":       Assembly("glazing_irr", empirical="3gpp_irr_glass", note="metal-oxide coated (low-E) glass"),
    "wood_door":         Assembly("wood_door", [("wood", 0.044)], note="44mm solid timber door"),
    "office_door":       Assembly("office_door", [("chipboard", 0.044)], note="44mm solid-core door (as chipboard), incl. FD30"),
    "metal":             Assembly("metal", empirical="metal", note="steel door / lift shaft / foil-backed"),
    # ASSUMPTION, not from a standard: one row of loaded pallet/tote racking. Contents vary
    # from a few dB (empty) to near-opaque (metal goods, liquids): also run it as "metal".
    "racking":           Assembly("racking", extra_db=10.0, note="one loaded rack row; assumed 10 dB, no measured source"),
}


def loss_table(assembly: Assembly, f_ghz: float, step_deg: float = 1.0, max_incidence_deg: float = 80.0):
    """Precomputed loss vs incidence angle, 0..90 deg, for fast lookup."""
    angles = np.arange(0, 90 + step_deg, step_deg)
    return angles, assembly.loss_db(f_ghz, np.radians(angles), max_incidence_deg)
