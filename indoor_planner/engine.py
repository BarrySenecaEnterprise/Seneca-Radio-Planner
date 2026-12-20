# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Seneca Enterprise Ltd. Part of Seneca Radio Planner; see LICENSE.
"""Multi-wall indoor propagation engine (single floor).

Path loss from each radio to every grid point:
    PL = FSPL(f, d0=1 m) + 10 * n * log10(d3D / d0) + sum of wall losses crossed
d3D includes the radio's mounting height and the receiver height. n = 2 (free
space) by default, as in the COST 231 / Motley-Keenan multi-wall model, where
walls are counted explicitly. Each wall's loss depends on the angle the
straight ray crosses it at (see materials.py). Walls are full height unless
given a height (racking, screens): a ray passing above the top loses nothing.

Uncalibrated predictions are deliberately pessimistic: wanted signal is reduced
by a margin of z * sigma (z = 1.28 for 90 % location confidence), where sigma is
the assumed spread between this model and reality. Interference is NOT reduced,
so SINR is pessimistic too.

The device's antenna gain (`rx_gain_dbi`) is added to everything it receives,
wanted signal and interference alike. Diffraction round wall ends is optional
(`diffraction=True`): see diffraction_loss_grid.

Not modelled (yet): reflections/waveguiding along corridors (pessimistic),
diffraction over the top of racking, furniture/people, other floors, antenna
patterns (radios are omni), uplink.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np

from materials import LIBRARY, loss_table

# 3GPP TS 38.101-1 Table 5.3.2-1: max transmission bandwidth N_RB, FR1
NR_RB = {
    15: {5: 25, 10: 52, 15: 79, 20: 106, 25: 133, 30: 160, 35: 188, 40: 216, 45: 242, 50: 270},
    30: {5: 11, 10: 24, 15: 38, 20: 51, 25: 65, 30: 78, 35: 92, 40: 106, 45: 119, 50: 133,
         60: 162, 70: 189, 80: 217, 90: 245, 100: 273},
}
# 3GPP TS 36.101 Table 5.6-1
LTE_RB = {1.4: 6, 3: 15, 5: 25, 10: 50, 15: 75, 20: 100}
WIFI_BW = (20, 40, 80, 160, 320)
TECHS = ("wifi", "nr", "lte")


class ConfigError(ValueError):
    pass


@dataclass
class Radio:
    name: str
    x: float
    y: float
    eirp_dbm: float          # total EIRP across the channel
    channel: str             # radios with the same channel string interfere
    tech: str = "wifi"       # wifi | nr | lte
    bandwidth_mhz: float = 20
    scs_khz: int = 30        # NR only
    z: float = 2.3           # antenna height above floor, m (under a 2.4 m ceiling)
    cell: str | None = None  # radios with the same cell id are one cell (multi-RU / DAS):
                             # their power adds and they do not interfere with each other

    def __post_init__(self):
        if self.tech not in TECHS:
            raise ConfigError(f"{self.name}: tech must be one of {TECHS}, got {self.tech!r}")
        for f in ("x", "y", "eirp_dbm", "z", "bandwidth_mhz"):
            v = getattr(self, f)
            if not isinstance(v, (int, float)) or not math.isfinite(v):
                raise ConfigError(f"{self.name}: {f} must be a number, got {v!r}")
        if self.z < 0:
            raise ConfigError(f"{self.name}: height z must be >= 0")
        if self.tech == "nr":
            table = NR_RB.get(self.scs_khz)
            if table is None:
                raise ConfigError(f"{self.name}: NR subcarrier spacing must be one of {sorted(NR_RB)} kHz")
            if self.bandwidth_mhz not in table:
                raise ConfigError(f"{self.name}: NR {self.bandwidth_mhz} MHz is not valid at {self.scs_khz} kHz; "
                                  f"valid: {sorted(table)}")
        elif self.tech == "lte" and self.bandwidth_mhz not in LTE_RB:
            raise ConfigError(f"{self.name}: LTE bandwidth must be one of {sorted(LTE_RB)} MHz")
        elif self.tech == "wifi" and self.bandwidth_mhz not in WIFI_BW:
            raise ConfigError(f"{self.name}: Wi-Fi channel width must be one of {WIFI_BW} MHz")

    def subcarriers(self) -> int | None:
        if self.tech == "nr":
            return 12 * NR_RB[self.scs_khz][self.bandwidth_mhz]
        if self.tech == "lte":
            return 12 * LTE_RB[self.bandwidth_mhz]
        return None


def fspl_db(d_m, f_ghz):
    return 20 * np.log10(4 * np.pi * np.maximum(d_m, 1e-3) * f_ghz * 1e9 / 299_792_458.0)


class Grid:
    def __init__(self, width_m, height_m, res_m=0.25, x0=0.0, y0=0.0):
        if width_m <= 0 or height_m <= 0 or res_m <= 0:
            raise ConfigError("grid dimensions and resolution must be positive")
        self.res = res_m
        self.xs = x0 + (np.arange(int(math.ceil(width_m / res_m))) + 0.5) * res_m
        self.ys = y0 + (np.arange(int(math.ceil(height_m / res_m))) + 0.5) * res_m
        self.X, self.Y = np.meshgrid(self.xs, self.ys)
        self.extent = (x0, x0 + len(self.xs) * res_m, y0 + len(self.ys) * res_m, y0)


def wall_loss_grid(radio, walls, grid, f_ghz, library=LIBRARY, max_incidence_deg=80.0,
                   merge_m=0.15, eps=1e-9, rx_height_m=1.0):
    """Total wall loss (dB) on every grid point for one radio, plus crossing count.

    Hits on different walls that fall within `merge_m` of each other along the
    same ray are one physical crossing (a wall split into pieces, two walls
    meeting at a corner, overlapping corner blocks, duplicates): only the
    largest loss in such a cluster is charged. Two genuinely separate walls
    closer than merge_m are therefore under-counted; keep merge_m below the
    spacing of real double walls.
    """
    sx, sy = float(radio.x), float(radio.y)
    px, py = grid.X.ravel().astype(float), grid.Y.ravel().astype(float)
    rx, ry = px - sx, py - sy
    rlen = np.hypot(rx, ry)
    tables = {}
    hp, hd, hl = [], [], []           # pixel index, distance along ray, loss
    for w in walls:
        asm = library[w.assembly].at_thickness(w.thickness)
        if asm.name not in tables:
            tables[asm.name] = loss_table(asm, f_ghz, max_incidence_deg=max_incidence_deg)
        angles, losses = tables[asm.name]
        wx, wy = w.x2 - w.x1, w.y2 - w.y1
        denom = rx * wy - ry * wx
        with np.errstate(divide="ignore", invalid="ignore"):
            qx, qy = w.x1 - sx, w.y1 - sy
            t = (qx * wy - qy * wx) / denom
            u = (qx * ry - qy * rx) / denom
        hit = (np.abs(denom) > 1e-12) & (t > eps) & (t < 1 - eps) & (u >= -eps) & (u <= 1 + eps)
        if getattr(w, "height", None) is not None:
            with np.errstate(invalid="ignore"):
                hit &= radio.z + (rx_height_m - radio.z) * t <= w.height      # ray height at the crossing
        if not hit.any():
            continue
        idx = np.nonzero(hit)[0]
        cos_inc = np.abs(denom[idx]) / (rlen[idx] * math.hypot(wx, wy))
        theta = np.degrees(np.arccos(np.clip(cos_inc, 0, 1)))
        hp.append(idx); hd.append(t[idx] * rlen[idx]); hl.append(np.interp(theta, angles, losses))
    total = np.zeros(px.shape, float)
    count = np.zeros(px.shape, float)
    if hp:
        p = np.concatenate(hp); d = np.concatenate(hd); l = np.concatenate(hl)
        order = np.lexsort((d, p))
        p, d, l = p[order], d[order], l[order]
        new_cluster = np.ones(len(p), bool)
        new_cluster[1:] = (p[1:] != p[:-1]) | (d[1:] - d[:-1] > merge_m)
        starts = np.nonzero(new_cluster)[0]
        cluster_loss = np.maximum.reduceat(l, starts)
        cluster_pix = p[starts]
        total = np.bincount(cluster_pix, weights=cluster_loss, minlength=len(px)).astype(float)
        count = np.bincount(cluster_pix, minlength=len(px)).astype(float)
    return total.reshape(grid.X.shape), count.reshape(grid.X.shape)


def knife_edge_db(v):
    """ITU-R P.526 single knife-edge loss J(v), dB (6 dB when the edge just touches the path)."""
    v = np.maximum(np.asarray(v, float), -0.78)
    return np.maximum(6.9 + 20 * np.log10(np.sqrt((v - 0.1) ** 2 + 1) + v - 0.1), 0.0)


def wall_edges(walls, f_ghz, library=LIBRARY, min_loss_db=6.0, join_m=0.25, off_m=0.02):
    """Vertical edges that signal can bend round: free ends and outside corners of walls losing more than min_loss_db.

    Lighter walls are ignored, because bending costs at least 6 dB and going straight through is easier.
    Wall ends within join_m of each other are one corner. The edge sits off_m outside it, on the
    side away from the walls. Ends where a wall simply carries on in a straight line are not edges.
    """
    ends, loss = [], {}
    for w in walls:
        asm = library[w.assembly].at_thickness(w.thickness)
        if asm.name not in loss:
            loss[asm.name] = float(asm.loss_db(f_ghz, 0.0))
        n = math.hypot(w.x2 - w.x1, w.y2 - w.y1)
        if loss[asm.name] <= min_loss_db or n < 1e-6:
            continue
        ux, uy = (w.x2 - w.x1) / n, (w.y2 - w.y1) / n
        ends += [(w.x1, w.y1, ux, uy), (w.x2, w.y2, -ux, -uy)]       # position, direction into the wall
    ends = np.array(ends, float).reshape(-1, 4)
    out, used = [], np.zeros(len(ends), bool)
    for i in range(len(ends)):
        if used[i]:
            continue
        near = ~used & (np.hypot(ends[:, 0] - ends[i, 0], ends[:, 1] - ends[i, 1]) <= join_m)
        used |= near
        away = -ends[near, 2:].sum(axis=0)
        n = math.hypot(*away)
        if n < 0.3:
            continue
        p = ends[near, :2].mean(axis=0)
        for _ in range(3):                                           # just past the tip of every wall that meets here
            for ex, ey, ux, uy in ends[near]:
                short = off_m + (p[0] - ex) * ux + (p[1] - ey) * uy
                if short > 0 and -(ux * away[0] + uy * away[1]) > 0.3:
                    p = p - short * np.array([ux, uy])
        out.append((float(p[0]), float(p[1])))
    return out


def diffraction_loss_grid(radio, walls, grid, f_ghz, direct_loss, library=LIBRARY, max_incidence_deg=80.0,
                          rx_height_m=1.0, edges=None):
    """Loss (dB, on top of free space) of the best path bent once round a wall end or corner; inf where none helps.

    radio -> edge -> receiver in plan, with the ITU-R P.526 knife-edge loss for the extra distance, plus the
    loss of any walls the two legs cross. Only points whose straight path loses more than that can gain are
    worked out. Cautious choices: one bend only, and part-height walls count as full height on both legs
    (bending over the top isn't modelled).
    """
    best = np.full(grid.X.shape, np.inf)
    lam = 0.299792458 / f_ghz
    full = [w if getattr(w, "height", None) is None else replace(w, height=None) for w in walls]
    edges = wall_edges(walls, f_ghz, library) if edges is None else edges
    if not edges:
        return best
    leg = _Points(np.array([e[0] for e in edges]), np.array([e[1] for e in edges]))
    first, _ = wall_loss_grid(radio, full, leg, f_ghz, library, max_incidence_deg)
    dz2 = (radio.z - rx_height_m) ** 2
    dh = np.hypot(grid.X - radio.x, grid.Y - radio.y)
    for (ex, ey), l1 in zip(edges, first):
        around = math.hypot(ex - radio.x, ey - radio.y) + np.hypot(grid.X - ex, grid.Y - ey)
        extra = np.sqrt(around ** 2 + dz2) - np.sqrt(dh ** 2 + dz2)
        bend = l1 + knife_edge_db(2 * np.sqrt(np.maximum(extra, 0) / lam))
        todo = bend < np.minimum(direct_loss, best)
        if not todo.any():
            continue
        second, _ = wall_loss_grid(_Points(ex, ey), full, _Points(grid.X[todo], grid.Y[todo]), f_ghz, library, max_incidence_deg)
        best[todo] = np.minimum(best[todo], bend[todo] + second)
    return best


class _Points:
    """A start point (x, y) or a set of receiver points (X, Y) for wall_loss_grid."""
    def __init__(self, x, y):
        self.x, self.y, self.X, self.Y, self.z = x, y, x, y, 0.0


def margin_db(sigma_db, confidence=0.90):
    """One-sided normal quantile * sigma: signal exceeds (prediction - margin) at `confidence` of locations."""
    from statistics import NormalDist
    return NormalDist().inv_cdf(confidence) * sigma_db


def predict(radios, walls, grid, f_ghz, n_exp=2.0, noise_figure_db=7.0, rx_height_m=1.0,
            margin=0.0, max_incidence_deg=80.0, rx_cache=None, rx_gain_dbi=0.0, diffraction=False):
    """Received power per radio; best server, SINR and RSRP per technology layer.

    Returns {"rx": (radios,ny,nx) unmargined dBm, "layers": {tech: {...}}}.
    Each layer: best (index into radios: strongest unit of the serving cell),
    best_cell (index into cells), cells (cell ids), best_dbm, rsrp (cellular), sinr, snr.
    `margin` (dB) is subtracted from the wanted signal only.
    `rx_gain_dbi` is the device's antenna gain. `diffraction` lets signal bend round wall ends and corners.
    `rx_cache` (optional dict) reuses per-radio received power between calls
    with the same walls/grid/settings, e.g. when only one radio moves.
    """
    if not radios:
        raise ConfigError("no radios defined")
    rx_dbm = []
    edges = wall_edges(walls, f_ghz) if diffraction else None
    for r in radios:
        ck = (r.x, r.y, r.z, r.eirp_dbm)
        if rx_cache is not None and ck in rx_cache:
            rx_dbm.append(rx_cache[ck])
            continue
        d3 = np.sqrt((grid.X - r.x) ** 2 + (grid.Y - r.y) ** 2 + (r.z - rx_height_m) ** 2)
        d3 = np.maximum(d3, 0.1)
        pl = fspl_db(1.0, f_ghz) + 10 * n_exp * np.log10(d3)
        wl, _ = wall_loss_grid(r, walls, grid, f_ghz, max_incidence_deg=max_incidence_deg, rx_height_m=rx_height_m)
        if diffraction:                        # the stronger of straight through and round the corner
            wl = np.minimum(wl, diffraction_loss_grid(r, walls, grid, f_ghz, wl, max_incidence_deg=max_incidence_deg,
                                                      rx_height_m=rx_height_m, edges=edges))
        rx_dbm.append(r.eirp_dbm + rx_gain_dbi - pl - wl)
        if rx_cache is not None:
            rx_cache[ck] = rx_dbm[-1]
    rx = np.stack(rx_dbm)
    lin = 10 ** (rx / 10)
    chans = np.array([r.channel for r in radios])

    layers = {}
    for tech in sorted({r.tech for r in radios}):
        idx = [k for k, r in enumerate(radios) if r.tech == tech]
        cells, members = [], {}
        for k in idx:
            c = radios[k].cell or radios[k].name
            if c not in members:
                cells.append(c); members[c] = []
            members[c].append(k)
        for c, ks in members.items():
            r0 = radios[ks[0]]
            for k in ks[1:]:
                r = radios[k]
                if (r.channel, r.bandwidth_mhz, r.scs_khz) != (r0.channel, r0.bandwidth_mhz, r0.scs_khz):
                    raise ConfigError(f"cell {c!r}: radios {r0.name} and {r.name} must share channel, "
                                      "bandwidth and subcarrier spacing")
        cell_rx = np.stack([10 * np.log10(lin[members[c]].sum(axis=0)) for c in cells])
        # selection metric: RSRP (per resource element) for cellular, channel power for Wi-Fi
        norm = np.array([10 * np.log10(radios[members[c][0]].subcarriers()) if radios[members[c][0]].subcarriers()
                         else 0.0 for c in cells])
        sel = np.argmax(cell_rx - norm[:, None, None], axis=0)
        best_dbm = np.take_along_axis(cell_rx, sel[None], 0)[0] - margin
        best = np.zeros(sel.shape, int)          # strongest radio unit within the serving cell
        sinr = np.empty_like(best_dbm)
        snr = np.empty_like(best_dbm)
        for ci, c in enumerate(cells):
            m = sel == ci
            if not m.any():
                continue
            ks = members[c]
            best[m] = np.array(ks)[np.argmax(rx[ks][:, m], axis=0)]
            r = radios[ks[0]]
            noise = 10 ** ((-174 + 10 * np.log10(r.bandwidth_mhz * 1e6) + noise_figure_db) / 10)
            co = (chans == r.channel)
            co[ks] = False
            interf = lin[co][:, m].sum(axis=0) if co.any() else 0.0
            sinr[m] = best_dbm[m] - 10 * np.log10(interf + noise)
            snr[m] = best_dbm[m] - 10 * np.log10(noise)
        out = {"best": best, "best_cell": sel, "cells": cells, "best_dbm": best_dbm, "sinr": sinr, "snr": snr}
        if tech in ("nr", "lte"):
            # RSRP estimate assumes EIRP is spread evenly over all subcarriers
            # (reference signals not power-boosted)
            out["rsrp"] = best_dbm - norm[sel]
        layers[tech] = out
    return {"rx": rx, "layers": layers}

