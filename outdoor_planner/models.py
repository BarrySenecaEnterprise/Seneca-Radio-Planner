# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Seneca Enterprise Ltd. Part of Seneca Radio Planner; see LICENSE.
"""Propagation building blocks for the outdoor planner.

All formulas are from the cited standards; frequencies in GHz, distances in
metres, heights in metres above local ground, losses in dB (positive = loss).

  path_loss_38901   3GPP TR 38.901 V17 Table 7.4.1-1: RMa, UMa, UMi-Street Canyon,
                    LOS and NLOS, with the standard's shadow-fading sigma. SMa (suburban, low-rise
                    housing) is ITU-R M.2135 suburban macro: the RMa formulas with the real roof height
  o2i_loss          3GPP TR 38.901 7.4.3.1 outdoor-to-indoor building penetration
  knife_edge_loss   ITU-R P.526-15 single knife-edge diffraction J(nu)
  foliage_loss      Weissberger's modified exponential decay (as used in ITU-R P.833 studies)
  antenna_gain      3GPP TR 38.901 Table 7.3-1 sector pattern with peak gain, beamwidths, tilt
"""
from __future__ import annotations

import numpy as np

C = 299_792_458.0
SCENARIOS = ("UMa", "UMi", "RMa", "SMa")

# shadow fading sigma (dB), Table 7.4.1-1
SIGMA_SF = {
    "UMa": {"LOS": 4.0, "NLOS": 6.0},
    "UMi": {"LOS": 4.0, "NLOS": 7.82},
    "RMa": {"LOS1": 4.0, "LOS2": 6.0, "NLOS": 8.0},
}


def _l10(x):
    return np.log10(np.maximum(x, 1e-9))


def _breakpoint_effective(h_bs, h_ut, fc_ghz, h_e=1.0):
    """d'_BP = 4 h'_BS h'_UT fc / c with effective heights h' = h - h_E (UMa/UMi)."""
    return 4 * np.maximum(h_bs - h_e, 0.1) * np.maximum(h_ut - h_e, 0.1) * fc_ghz * 1e9 / C


def path_loss_38901(scenario, d2d, h_bs, h_ut, fc_ghz, los, h_bldg=5.0, w_street=20.0):
    """Return (path loss dB, shadow-fading sigma dB) arrays.

    d2d: horizontal distance (m), clamped to the model minimum of 10 m.
    los: boolean array (True = line of sight).
    h_bldg, w_street: RMa/SMa average building height and street width (defaults 5 m / 20 m).
    Beyond the validity limits (d2d > 5 km UMa/UMi, 10 km RMa LOS) the formulas
    are extrapolated; the planner warns about this.
    """
    d2d = np.maximum(np.asarray(d2d, float), 10.0)
    h_ut = np.asarray(h_ut, float) + 0 * d2d
    los = np.asarray(los, bool) + np.zeros(d2d.shape, bool)
    d3d = np.sqrt(d2d ** 2 + (h_bs - h_ut) ** 2)
    f = fc_ghz
    if scenario == "SMa":                                    # same formulas and sigmas; the roof height is what differs
        scenario = "RMa"

    if scenario == "UMa":
        dbp = _breakpoint_effective(h_bs, h_ut, f)
        pl1 = 28.0 + 22 * _l10(d3d) + 20 * np.log10(f)
        pl2 = 28.0 + 40 * _l10(d3d) + 20 * np.log10(f) - 9 * _l10(dbp ** 2 + (h_bs - h_ut) ** 2)
        pl_los = np.where(d2d <= dbp, pl1, pl2)
        pl_nlos_p = 13.54 + 39.08 * _l10(d3d) + 20 * np.log10(f) - 0.6 * (h_ut - 1.5)
        sig_los = np.full(d2d.shape, SIGMA_SF["UMa"]["LOS"])
        sig_nlos = SIGMA_SF["UMa"]["NLOS"]
    elif scenario == "UMi":
        dbp = _breakpoint_effective(h_bs, h_ut, f)
        pl1 = 32.4 + 21 * _l10(d3d) + 20 * np.log10(f)
        pl2 = 32.4 + 40 * _l10(d3d) + 20 * np.log10(f) - 9.5 * _l10(dbp ** 2 + (h_bs - h_ut) ** 2)
        pl_los = np.where(d2d <= dbp, pl1, pl2)
        pl_nlos_p = 35.3 * _l10(d3d) + 22.4 + 21.3 * np.log10(f) - 0.3 * (h_ut - 1.5)
        sig_los = np.full(d2d.shape, SIGMA_SF["UMi"]["LOS"])
        sig_nlos = SIGMA_SF["UMi"]["NLOS"]
    elif scenario == "RMa":
        h, W = h_bldg, w_street
        dbp = 2 * np.pi * h_bs * h_ut * f * 1e9 / C          # actual heights for RMa

        def pl1_of(d):
            return (20 * _l10(40 * np.pi * d * f / 3) + min(0.03 * h ** 1.72, 10) * _l10(d)
                    - min(0.044 * h ** 1.72, 14.77) + 0.002 * np.log10(h) * d)

        pl1 = pl1_of(d3d)
        d3d_bp = np.sqrt(dbp ** 2 + (h_bs - h_ut) ** 2)
        pl2 = pl1_of(d3d_bp) + 40 * _l10(d3d / d3d_bp)
        pl_los = np.where(d2d <= dbp, pl1, pl2)
        pl_nlos_p = (161.04 - 7.1 * np.log10(W) + 7.5 * np.log10(h)
                     - (24.37 - 3.7 * (h / h_bs) ** 2) * np.log10(h_bs)
                     + (43.42 - 3.1 * np.log10(h_bs)) * (_l10(d3d) - 3)
                     + 20 * np.log10(f) - (3.2 * (np.log10(11.75 * h_ut)) ** 2 - 4.97))
        sig_los = np.where(d2d <= dbp, SIGMA_SF["RMa"]["LOS1"], SIGMA_SF["RMa"]["LOS2"])
        sig_nlos = SIGMA_SF["RMa"]["NLOS"]
    else:
        raise ValueError(f"scenario must be one of {SCENARIOS}")

    pl_nlos = np.maximum(pl_los, pl_nlos_p)
    pl = np.where(los, pl_los, pl_nlos)
    sigma = np.where(los, sig_los, sig_nlos)
    return pl, sigma


def pl_los_nlos(scenario, d2d, h_bs, h_ut, fc_ghz, **kw):
    """Both LOS and NLOS path loss (and sigmas), for blending (e.g. foliage)."""
    pl_l, s_l = path_loss_38901(scenario, d2d, h_bs, h_ut, fc_ghz, True, **kw)
    pl_n, s_n = path_loss_38901(scenario, d2d, h_bs, h_ut, fc_ghz, False, **kw)
    return pl_l, s_l, pl_n, s_n


def o2i_loss(fc_ghz, model="low", d_in_m=5.0):
    """Outdoor-to-indoor penetration loss and its sigma (38.901 7.4.3.1).

    low:  30 % standard glass, 70 % concrete (older buildings)
    high: 70 % IRR (low-E) glass, 30 % concrete (modern, thermally efficient)
    d_in_m: distance inside the building (PL_in = 0.5 dB/m). 38.901 draws it at
    random (min of two U(0, 25 m)); 5 m is a mid value.
    """
    f = fc_ghz
    l_glass = 2 + 0.2 * f
    l_irr = 23 + 0.3 * f
    l_conc = 5 + 4 * f
    if model == "low":
        tw = 5 - 10 * np.log10(0.3 * 10 ** (-l_glass / 10) + 0.7 * 10 ** (-l_conc / 10))
        sig = 4.4
    elif model == "high":
        tw = 5 - 10 * np.log10(0.7 * 10 ** (-l_irr / 10) + 0.3 * 10 ** (-l_conc / 10))
        sig = 6.5
    else:
        raise ValueError("o2i model must be 'low' or 'high'")
    return tw + 0.5 * d_in_m, sig


def foliage_loss(fc_ghz, depth_m):
    """Weissberger: loss through `depth_m` of foliage (in leaf), valid 0.23-95 GHz, depth < 400 m."""
    d = np.clip(np.asarray(depth_m, float), 0, 400)
    fk = fc_ghz ** 0.284
    return np.where(d <= 14, 0.45 * fk * d, 1.33 * fk * d ** 0.588)


def knife_edge_loss(nu):
    """ITU-R P.526-15 eq. 31: single knife-edge diffraction loss J(nu), 0 for nu <= -0.78."""
    nu = np.asarray(nu, float)
    j = 6.9 + 20 * np.log10(np.sqrt((nu - 0.1) ** 2 + 1) + nu - 0.1)
    return np.where(nu > -0.78, j, 0.0)


def antenna_gain(az_off_deg, el_deg, gain_dbi=0.0, hpbw_h=65.0, hpbw_v=65.0, tilt_deg=0.0,
                 fbr_db=30.0, sla_v_db=30.0):
    """Gain (dBi) towards a point at horizontal offset az_off_deg from boresight
    and elevation el_deg (negative = below the horizon). tilt_deg is downtilt
    (positive down). hpbw_h=None gives an omni pattern in azimuth.
    3GPP TR 38.901 Table 7.3-1 with the element gain replaced by gain_dbi.
    """
    az = (np.asarray(az_off_deg, float) + 180) % 360 - 180
    a_v = -np.minimum(12 * ((np.asarray(el_deg, float) + tilt_deg) / hpbw_v) ** 2, sla_v_db)
    a_h = 0.0 if hpbw_h is None else -np.minimum(12 * (az / hpbw_h) ** 2, fbr_db)
    return gain_dbi - np.minimum(-(a_v + a_h), fbr_db)
