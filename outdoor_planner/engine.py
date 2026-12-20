# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Seneca Enterprise Ltd. Part of Seneca Radio Planner; see LICENSE.
"""Outdoor private 5G / LTE prediction over a LIDAR surface.

For each sector and pixel:
  state   LOS if nothing above the path; LOS through trees if only canopy is in
          the way; NLOS if a building or the ground is in the way (terrain.py)
  diff.   Deygout three-edge diffraction built from ITU-R P.526 knife edges: a few
          dB where a clear path grazes an obstacle, and the shadow loss behind the
          buildings or hills actually on the path, so signal recovers over open ground
          behind them. Behind buildings the NLOS formula is the most loss applied.
          Behind hills there is no such limit.
  PL      3GPP TR 38.901 (UMa / UMi / RMa / SMa) LOS or NLOS formula for that state.
          Trees: Weissberger foliage loss for the metres of canopy on the path, added
          whether or not a building or hill is in the way too. Never more than NLOS on
          open or building paths: signal can't do worse than the over/around estimate.
          Indoor pixels (inside a footprint): + 38.901 O2I loss (low/high model).
  gain    38.901 sector pattern (peak gain, beamwidths, downtilt, front-to-back)
Then per pixel: serving cell on RSRP, downlink SINR against every other cell
on the same channel at full load, uplink SNR for a UE at full power over
`ul_prb` resource blocks. The device antenna gain (`ue_gain_dbi`) raises the wanted
signal and the interference alike, because its direction isn't modelled.

Uncalibrated margin: the wanted signal (DL and UL) is reduced by 1.2816 x sigma,
the 90 % one-sided point, where sigma is the 38.901 shadow-fading sigma of the
serving path's state (combined with the O2I sigma indoors), floored at
`sigma_floor_db`. Interference is not reduced. With survey calibration the
measured sigma replaces it, and a model-high bias is added.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from models import SCENARIOS, antenna_gain, foliage_loss, o2i_loss, pl_los_nlos
from terrain import Grid, analyse_paths

Z90 = 1.2815515655446004
NR_RB = {
    15: {5: 25, 10: 52, 15: 79, 20: 106, 25: 133, 30: 160, 35: 188, 40: 216, 45: 242, 50: 270},
    30: {5: 11, 10: 24, 15: 38, 20: 51, 25: 65, 30: 78, 35: 92, 40: 106, 45: 119, 50: 133,
         60: 162, 70: 189, 80: 217, 90: 245, 100: 273},
}
LTE_RB = {1.4: 6, 3: 15, 5: 25, 10: 50, 15: 75, 20: 100}
STATE_NAMES = {0: "LOS", 1: "LOS through trees", 2: "NLOS building", 3: "NLOS terrain"}


class ConfigError(ValueError):
    pass


@dataclass
class Sector:
    name: str
    site: str
    x: float
    y: float
    height_m: float               # antenna height above local ground
    tx_power_dbm: float           # total conducted power across the channel
    azimuth_deg: float = 0.0      # bearing, degrees clockwise from grid north
    tilt_deg: float = 0.0         # downtilt, positive = down
    gain_dbi: float = 0.0
    hpbw_h_deg: float | None = 65.0   # None = omni
    hpbw_v_deg: float = 65.0
    fbr_db: float = 30.0
    cable_loss_db: float = 0.0
    channel: str = "1"
    tech: str = "nr"
    bandwidth_mhz: float = 100
    scs_khz: int = 30
    cell: str | None = None       # sectors sharing a cell id are one cell (multi-RU)
    scenario: str = "UMa"
    roof_height_m: float = 5.0    # typical roof height around the mast, used by SMa only

    def __post_init__(self):
        if self.tech not in ("nr", "lte"):
            raise ConfigError(f"{self.name}: tech must be 'nr' or 'lte'")
        if self.scenario not in SCENARIOS:
            raise ConfigError(f"{self.name}: scenario must be one of {SCENARIOS}")
        if not (5 <= self.roof_height_m <= 50):
            raise ConfigError(f"{self.name}: roof_height_m {self.roof_height_m} outside the formula's 5-50 m")
        if self.tech == "nr":
            t = NR_RB.get(self.scs_khz)
            if t is None or self.bandwidth_mhz not in t:
                raise ConfigError(f"{self.name}: NR {self.bandwidth_mhz} MHz @ {self.scs_khz} kHz is not a 3GPP "
                                  f"channel; valid: {sorted(t) if t else 'scs 15 or 30'}")
        elif self.bandwidth_mhz not in LTE_RB:
            raise ConfigError(f"{self.name}: LTE bandwidth must be one of {sorted(LTE_RB)}")
        if not (1 <= self.height_m <= 150):
            raise ConfigError(f"{self.name}: antenna height {self.height_m} m outside 1-150 m")

    @property
    def n_rb(self):
        return NR_RB[self.scs_khz][self.bandwidth_mhz] if self.tech == "nr" else LTE_RB[self.bandwidth_mhz]

    @property
    def scs_hz(self):
        return (self.scs_khz if self.tech == "nr" else 15) * 1e3

    @property
    def eirp_dbm(self):
        return self.tx_power_dbm + self.gain_dbi - self.cable_loss_db


@dataclass
class Settings:
    fc_ghz: float
    h_ut: float = 1.5
    o2i_model: str = "low"            # low | high | none
    o2i_depth_m: float = 5.0
    ue_noise_figure_db: float = 7.0
    gnb_noise_figure_db: float = 5.0
    interference_allowance_db: float = 3.0   # fixed rise in downlink noise for other operators' masts not modelled
    ue_gain_dbi: float = 0.0           # device antenna gain, same towards every sector
    ue_eirp_dbm: float | None = None   # None = power class 3 (23 dBm) + ue_gain_dbi
    ul_prb: int = 10
    sigma_floor_db: float = 6.0
    calibration: dict | None = None    # {"sigma_db", "bias_db"} from a survey
    clutter_m: float = 2.0
    r_max_m: float | None = None
    extra: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.ue_eirp_dbm is None:
            self.ue_eirp_dbm = 23.0 + self.ue_gain_dbi
        if not (math.isfinite(self.interference_allowance_db) and 0 <= self.interference_allowance_db <= 30):
            raise ConfigError("interference_allowance_db must be between 0 and 30 dB")


def sector_paths(grid, sector, st, cache=None):
    key = (sector.x, sector.y, sector.height_m)
    if cache is not None and key in cache:
        return cache[key]
    p = analyse_paths(grid, sector.x, sector.y, sector.height_m, st.h_ut, st.r_max_m, st.clutter_m, fc_ghz=st.fc_ghz)
    if cache is not None:
        cache[key] = p
    return p


def sector_loss(grid, sector, st, paths):
    """Coupling loss (PL - antenna gain + cable loss), sigma and state for one sector."""
    p = paths
    pl_l, s_l, pl_n, s_n = pl_los_nlos(sector.scenario, p["d2d"], sector.height_m, st.h_ut, st.fc_ghz,
                                     **({"h_bldg": sector.roof_height_m} if sector.scenario == "SMa" else {}))
    nlos_b, nlos_t = p["blocked_building"], p["blocked_terrain"]
    blocked = nlos_b | nlos_t
    # diffraction: partial Fresnel loss on clear paths, full loss behind the buildings
    # or hills actually on the path. Leaves on the path add to it. Behind buildings the
    # NLOS formula is the upper limit on the loss; behind hills it is not (38.901 NLOS
    # describes streets, not terrain)
    j = p["diff_loss_db"]
    leaves = foliage_loss(st.fc_ghz, p["veg_depth_m"])
    trees = (p["veg_depth_m"] > 0) & ~blocked
    pl_tree = np.minimum(pl_l + j + leaves, pl_n)
    pl_hill = pl_l + j + np.minimum(leaves, np.maximum(pl_n - pl_l, 0))
    pl_hill = np.where(p["n_obstacles"] <= 1, pl_hill, np.maximum(pl_hill, pl_n))
    pl = np.where(nlos_t, pl_hill, pl_tree)
    sigma = np.where(blocked | (trees & (pl_tree >= pl_n)), s_n, s_l)
    state = np.where(nlos_t, 3, np.where(nlos_b, 2, np.where(trees, 1, 0))).astype(np.uint8)
    if st.o2i_model != "none":
        o2i, s_o2i = o2i_loss(st.fc_ghz, st.o2i_model, st.o2i_depth_m)
        pl = pl + np.where(p["indoor"], o2i, 0.0)
        sigma = np.where(p["indoor"], np.hypot(sigma, s_o2i), sigma)
    # antenna pattern: bearing clockwise from north
    X, Y = grid.centres()
    bearing = np.degrees(np.arctan2(X - sector.x, Y - sector.y))
    el = np.degrees(np.arctan2(p["z_rx"] - p["z_tx"], np.maximum(p["d2d"], 1e-3)))
    g = antenna_gain(bearing - sector.azimuth_deg, el, sector.gain_dbi, sector.hpbw_h_deg, sector.hpbw_v_deg,
                     sector.tilt_deg, sector.fbr_db)
    coupling = pl - g + sector.cable_loss_db
    coupling = np.where(p["in_range"], coupling, np.inf)
    return coupling, sigma, state


def predict(grid: Grid, sectors: list[Sector], st: Settings, cache=None):
    if not sectors:
        raise ConfigError("no sectors defined")
    names = [s.name for s in sectors]
    if len(set(names)) != len(names):
        raise ConfigError(f"sector names must be unique: {names}")
    cache = {} if cache is None else cache
    cl, sig, state = [], [], []
    for s in sectors:
        c, sg, sta = sector_loss(grid, s, st, sector_paths(grid, s, st, cache))
        cl.append(c); sig.append(sg); state.append(sta)
    cl = np.stack(cl); sig = np.stack(sig); state = np.stack(state)
    rx = np.array([s.tx_power_dbm for s in sectors])[:, None, None] - cl + st.ue_gain_dbi   # coupling includes the mast antenna's gain
    lin = np.where(np.isfinite(rx), 10 ** (rx / 10), 0.0)

    cells, members = [], {}
    for k, s in enumerate(sectors):
        c = s.cell or s.name
        if c not in members:
            cells.append(c); members[c] = []
        members[c].append(k)
    for c, ks in members.items():
        a = sectors[ks[0]]
        for k in ks[1:]:
            b = sectors[k]
            if (b.channel, b.bandwidth_mhz, b.scs_khz, b.tech) != (a.channel, a.bandwidth_mhz, a.scs_khz, a.tech):
                raise ConfigError(f"cell {c!r}: {a.name} and {b.name} must share tech, channel, bandwidth and SCS")
    cell_lin = np.stack([lin[ks].sum(axis=0) for ks in members.values()])
    cell_dbm = 10 * np.log10(np.maximum(cell_lin, 1e-30))
    norm = np.array([10 * np.log10(12 * sectors[members[c][0]].n_rb) for c in cells])
    best = np.argmax(cell_dbm - norm[:, None, None], axis=0)
    serving_dbm = np.take_along_axis(cell_dbm, best[None], 0)[0]
    has_signal = serving_dbm > -250

    # strongest unit within the serving cell: its state/sigma/coupling define margin and uplink
    unit = np.zeros(best.shape, int)
    for ci, c in enumerate(cells):
        m = best == ci
        ks = members[c]
        unit[m] = np.array(ks)[np.argmax(rx[ks][:, m], axis=0)]
    u_sig = np.take_along_axis(sig, unit[None], 0)[0]
    u_state = np.take_along_axis(state, unit[None], 0)[0]
    u_cl = np.take_along_axis(cl, unit[None], 0)[0]

    cal = st.calibration
    if cal and cal.get("sigma_db") is not None:
        margin = np.full(best.shape, Z90 * float(cal["sigma_db"]) + max(0.0, -float(cal.get("bias_db", 0.0))))
    else:
        margin = Z90 * np.maximum(u_sig, st.sigma_floor_db)

    sinr = np.empty(best.shape); snr = np.empty(best.shape); ul = np.empty(best.shape)
    chans = np.array([s.channel for s in sectors])
    for ci, c in enumerate(cells):
        m = best == ci
        if not m.any():
            continue
        s0 = sectors[members[c][0]]
        n_dl = 10 ** ((-174 + 10 * math.log10(s0.n_rb * 12 * s0.scs_hz) + st.ue_noise_figure_db) / 10)
        co = chans == s0.channel
        co[members[c]] = False
        interf = lin[co][:, m].sum(axis=0) if co.any() else 0.0
        wanted = serving_dbm[m] - margin[m]
        # SINR: own co-channel cells modelled; everyone else's masts as a fixed rise in the noise
        sinr[m] = wanted - 10 * np.log10(interf + n_dl * 10 ** (st.interference_allowance_db / 10))
        snr[m] = wanted - 10 * np.log10(n_dl)
        n_ul = -174 + 10 * math.log10(min(st.ul_prb, s0.n_rb) * 12 * s0.scs_hz) + st.gnb_noise_figure_db
        ul[m] = st.ue_eirp_dbm - u_cl[m] - margin[m] - n_ul

    rsrp = serving_dbm - margin - norm[best]
    nan = ~has_signal
    for a in (rsrp, sinr, snr, ul):
        a[nan] = np.nan
    return {
        "rsrp": rsrp, "sinr": sinr, "snr": snr, "ul_snr": ul, "best_cell": np.where(nan, -1, best),
        "cells": cells, "state": np.where(nan, 255, u_state).astype(np.uint8), "margin": margin,
        "sigma": u_sig, "indoor": sector_paths(grid, sectors[0], st, cache)["indoor"],
        "rx_unmargined": rx, "paths": cache,
    }
