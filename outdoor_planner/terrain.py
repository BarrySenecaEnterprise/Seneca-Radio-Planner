# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Seneca Enterprise Ltd. Part of Seneca Radio Planner; see LICENSE.
"""What lies on the straight path from an antenna to every pixel, from LIDAR.

Inputs are co-registered, north-up rasters on one grid:
  DTM  bare-earth ground height (m)
  DSM  first-return surface height: ground + buildings + trees (m)
  buildings  boolean footprint mask (from footprint polygons). Clutter
             (DSM - DTM above `clutter_m`) inside a footprint is building;
             outside it is vegetation. Without footprints, every clutter
             pixel is treated as building (pessimistic: NLOS, no foliage).

Rays are cast from the site every few tenths of a degree, sampled at the grid
resolution, and every receiver sample on a ray is tested against every sample
before it (exact straight-line test, 4/3-earth curvature included):
  blocked_terrain   ground (DTM) above the path
  blocked_building  a building above the path (the receiver's own building
                    is ignored for indoor receivers: its walls are the O2I loss)
  veg_depth_m       length of the path that runs through tree canopy. On a
                    blocked path this is the path over the worst obstacle, not
                    the straight line through it
Each pixel takes the result of the nearest ray sample.
"""
from __future__ import annotations

import math
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np

from models import knife_edge_loss

R_EARTH = 6_371_000.0


@dataclass
class Grid:
    dtm: np.ndarray
    dsm: np.ndarray
    buildings: np.ndarray        # bool
    x0: float                    # map x of the left edge
    y0: float                    # map y of the top edge
    res: float                   # pixel size, m (square pixels, north-up)
    crs: str | None = None
    has_footprints: bool = True

    def __post_init__(self):
        if self.dtm.shape != self.dsm.shape or self.dtm.shape != self.buildings.shape:
            raise ValueError("DTM, DSM and building mask must be the same shape")
        self.dsm = np.maximum(self.dsm, self.dtm)          # first return can't be below ground

    @property
    def shape(self):
        return self.dtm.shape

    def centres(self):
        ny, nx = self.shape
        xs = self.x0 + (np.arange(nx) + 0.5) * self.res
        ys = self.y0 - (np.arange(ny) + 0.5) * self.res
        return np.meshgrid(xs, ys)

    def rc(self, x, y):
        """Fractional (row, col) of map coordinates (pixel centres at .0)."""
        return (self.y0 - np.asarray(y)) / self.res - 0.5, (np.asarray(x) - self.x0) / self.res - 0.5

    def sample(self, arr, x, y, fill=np.nan):
        r, c = self.rc(x, y)
        ri, ci = np.rint(r).astype(int), np.rint(c).astype(int)
        ok = (ri >= 0) & (ri < self.shape[0]) & (ci >= 0) & (ci < self.shape[1])
        out = np.full(np.shape(ri), fill, dtype=float if arr.dtype != bool else float)
        out[ok] = arr[ri[ok], ci[ok]]
        return out

    def sample_smooth(self, arr, x, y):
        """Bilinear sample (NaN outside). For ground height: nearest-pixel steps
        would make one smooth slope look like several small obstacles."""
        r, c = self.rc(x, y)
        ok = self.contains(x, y)
        ny, nx = self.shape
        r = np.clip(r, 0, ny - 1); c = np.clip(c, 0, nx - 1)
        r0 = np.minimum(np.floor(r).astype(int), max(ny - 2, 0)); c0 = np.minimum(np.floor(c).astype(int), max(nx - 2, 0))
        r1 = np.minimum(r0 + 1, ny - 1); c1 = np.minimum(c0 + 1, nx - 1)
        fr, fc = r - r0, c - c0
        v = ((arr[r0, c0] * (1 - fc) + arr[r0, c1] * fc) * (1 - fr)
             + (arr[r1, c0] * (1 - fc) + arr[r1, c1] * fc) * fr)
        return np.where(ok, v, np.nan)

    def contains(self, x, y):
        r, c = self.rc(x, y)
        return (r >= -0.5) & (r < self.shape[0] - 0.5) & (c >= -0.5) & (c < self.shape[1] - 0.5)


def analyse_paths(grid: Grid, sx, sy, h_ant, h_ut=1.5, r_max=None, clutter_m=2.0, k_factor=4 / 3,
                  near_ignore_m=2.0, max_pairs=1_000_000, fc_ghz=3.5, ground_gap_m=10.0,
                  edge_sep_m=5.0):
    """Path obstruction from antenna (sx, sy, h_ant m above ground) to every pixel.

    Returns dict of grid-shaped arrays: d2d, z_tx, z_rx, blocked_terrain,
    blocked_building, veg_depth_m, indoor, in_range, plus
      nu_max        largest Fresnel-Kirchhoff parameter of any building/ground
                    obstacle (ITU-R P.526); > -0.78 means it intrudes into the
                    first Fresnel zone
      n_obstacles   number of separate building/ground obstructions above the path;
                    ground reappearing within ground_gap_m is the same hill
      diff_loss_db  diffraction loss over up to three edges (Deygout): the worst
                    edge, plus the worst edge on each side of it at least
                    edge_sep_m away, e.g. the near side of a wide roof or the
                    next house along
    """
    lam = 0.299792458 / fc_ghz
    if not grid.contains(sx, sy):
        raise ValueError(f"site ({sx:.1f}, {sy:.1f}) is outside the terrain raster")
    res = grid.res
    X, Y = grid.centres()
    d2d = np.hypot(X - sx, Y - sy)
    if r_max is None:
        r_max = float(d2d.max())
    step = res
    K = int(math.ceil(r_max / step)) + 1
    s_all = s = step * np.arange(1, K + 1)                           # sample distances
    n_az = max(360, int(math.ceil(2 * math.pi * r_max / (0.7 * res))))
    az = 2 * math.pi * np.arange(n_az) / n_az

    z_ground_site = float(grid.sample(grid.dtm, sx, sy))
    z_tx = z_ground_site + h_ant
    clutter = (grid.dsm - grid.dtm) > clutter_m
    bld_grid = grid.buildings & clutter if grid.has_footprints else clutter
    veg_grid = clutter & ~grid.buildings if grid.has_footprints else np.zeros_like(clutter)

    blk_t = np.zeros((n_az, K), bool)
    blk_b = np.zeros((n_az, K), bool)
    veg = np.zeros((n_az, K), np.float32)
    nu = np.full((n_az, K), -9.0, np.float32)
    nob = np.zeros((n_az, K), np.int16)
    dif = np.zeros((n_az, K), np.float32)
    sep = max(edge_sep_m, 2 * res)
    kk = np.arange(K)
    near_ok = s >= near_ignore_m                              # ignore the mast's own footprint
    bulge_den = 2 * k_factor * R_EARTH
    # work in blocks of receivers along a few rays at a time: receiver r only needs the obstacles
    # before it, and small blocks stay in the processor's cache
    R = 96
    B = max(1, int(max_pairs // (R * K)))
    # geometry shared by every ray, indexed (receiver r, obstacle k)
    f4 = np.float32
    d2 = np.maximum(s[:, None] - s[None, :], 1e-3)
    frac_all = (s[None, :] / s[:, None]).astype(f4)
    bulge_all = (s[None, :] * d2 / bulge_den).astype(f4)
    nu_scale_all = np.sqrt(2 * (s[None, :] + d2) / (lam * s[None, :] * d2)).astype(f4)
    del d2
    before_all = (kk[None, :] < kk[:, None]) & near_ok[None, :]

    x_lo, x_hi = grid.x0 + res / 2, grid.x0 + (grid.shape[1] - 0.5) * res      # edge pixel centres
    y_hi, y_lo = grid.y0 - res / 2, grid.y0 - (grid.shape[0] - 0.5) * res

    def batch(j0):
        a = az[j0:j0 + B]
        # stop at the edge of the raster: nothing beyond it is needed
        xs = sx + np.cos(a)[:, None] * s_all[None, :]
        ys = sy + np.sin(a)[:, None] * s_all[None, :]
        # samples up to one pixel outside take the edge value: they are the
        # nearest sample of some pixels in the outermost rows and columns
        xe, ye = np.clip(xs, x_lo, x_hi), np.clip(ys, y_lo, y_hi)
        inside = (np.abs(xs - xe) <= 1.5 * res) & (np.abs(ys - ye) <= 1.5 * res)
        far = np.nonzero(inside.any(axis=0))[0]
        if not len(far):
            return
        n = far[-1] + 1
        kk = np.arange(n, dtype=np.int32)
        xs, ys, inside = xe[:, :n], ye[:, :n], inside[:, :n]
        dtm_s = grid.sample_smooth(grid.dtm, xs, ys)
        dsm_s = dtm_s + grid.sample(grid.dsm - grid.dtm, xs, ys)   # clutter keeps its sharp edges
        b_s = grid.sample(bld_grid, xs, ys, fill=0) > 0
        v_s = grid.sample(veg_grid, xs, ys, fill=0) > 0
        # heights relative to the antenna, so single precision is plenty
        gnd = np.where(inside, dtm_s - z_tx, -1e9).astype(f4)
        can_top = np.where(inside, dsm_s - z_tx, -1e9).astype(f4)
        rx = gnd + f4(h_ut)
        tops = np.where(b_s, can_top, gnd)                     # hard obstacles: building tops, else ground
        # indoor receivers: ignore their own building (contiguous building run ending at r)
        last_free = np.maximum.accumulate(np.where(~b_s, kk[None, :], -1), axis=1)
        stop = np.where(b_s, last_free + 1, kk[None, :])        # obstacles k < stop[r] count
        for r0 in range(0, n, R):
            r1 = min(r0 + R, n)
            block(slice(j0, j0 + len(a)), r0, r1, kk[:r1], gnd[:, :r1], can_top[:, :r1], rx[:, r0:r1], tops[:, :r1],
                  b_s[:, :r1], v_s[:, :r1], stop[:, r0:r1])

    def block(rays, r0, r1, kk, gnd, can_top, rx, tops, b_s, v_s, stop):
        """Receivers r0..r1 on a few rays, against every obstacle before them. Arrays are (ray, receiver, obstacle)."""
        out = (rays, slice(r0, r1)); sk = s_all[:r1].astype(f4)
        valid = before_all[None, r0:r1, :r1] & (kk[None, None, :] < stop[:, :, None])
        line = rx[:, :, None] * frac_all[r0:r1, :r1] - bulge_all[r0:r1, :r1]
        above = tops[:, None, :] - line
        # Fresnel-Kirchhoff nu of every hard obstacle, P.526 eq. 26
        nu_k = np.where(valid, above * nu_scale_all[r0:r1, :r1], f4(-9.0))
        main = nu_k.argmax(axis=2)
        nu_p = np.take_along_axis(nu_k, main[:, :, None], 2)[:, :, 0]
        nu[out] = nu_p
        if v_s.any():
            veg[out] = ((can_top[:, None, :] > line) & valid & v_s[:, None, :] & ~(gnd[:, None, :] > line)).sum(axis=2) * step

        # blocked paths: what blocks them, and how many separate obstacles
        count = np.zeros(nu_p.shape, np.int16); by_ground = np.zeros(nu_p.shape, bool)
        jj, rr = np.nonzero(nu_p > 0)
        if len(jj):
            ok = valid[jj, rr]
            hard = (above[jj, rr] > 0) & ok
            bj = b_s[jj]
            by_ground[jj, rr] = ((gnd[jj] > line[jj, rr]) & ok).any(axis=1)
            by_bld = np.zeros(nu_p.shape, bool); by_bld[jj, rr] = (hard & bj).any(axis=1)
            blk_t[out] = by_ground; blk_b[out] = by_bld
            # every building start counts; ground counts only if nothing blocked
            # the path within the previous ground_gap_m (else it is the same hill)
            starts = hard.copy()
            starts[:, 1:] &= ~hard[:, :-1]
            gs = starts & ~bj
            if gs.any():
                q = np.nonzero(gs.any(axis=1))[0]
                last = np.maximum.accumulate(np.where(hard[q], kk[None, :], np.int32(-10 ** 6)), axis=1)
                same_hill = np.zeros((len(q), len(kk)), bool)
                same_hill[:, 1:] = (kk[None, 1:] - last[:, :-1]) * step <= ground_gap_m
                starts[q] &= ~(same_hill & ~bj[q])
            count[jj, rr] = starts.sum(axis=1)
            nob[out] = count

        # Deygout: every path whose worst edge enters the first Fresnel zone, however many
        # buildings it crosses, so the signal recovers over open ground behind the last one
        jm = np.where(nu_p > -0.78, knife_edge_loss(nu_p), 0.0)
        jj, rr = np.nonzero(nu_p > -0.78)
        if len(jj):
            pk = main[jj, rr]
            tp = tops[jj]
            zp, sp, sr = tp[np.arange(len(jj)), pk][:, None], sk[pk][:, None], sk[r0 + rr][:, None]
            ok = valid[jj, rr]
            # the path over the worst edge: antenna to edge, then edge to device
            left = kk[None, :] < pk[:, None]
            a_ = np.maximum(np.where(left, sk[None, :], sk[None, :] - sp), f4(1e-3))
            b_ = np.maximum(np.where(left, sp, sr) - sk[None, :], f4(1e-3))
            ln = np.where(left, zp * (sk[None, :] / sp), zp + (rx[jj, rr][:, None] - zp) * ((sk[None, :] - sp) / (sr - sp)))
            ln -= a_ * b_ / f4(bulge_den)
            v = (tp - ln) * np.sqrt(2 * (a_ + b_) / (f4(lam) * a_ * b_))
            v[~(ok & (np.abs(sk[None, :] - sp) >= sep))] = -9.0
            sides = [knife_edge_loss(np.where(m, v, f4(-9.0)).max(axis=1)) for m in (left, ~left)]
            # taper so the side edges fade in smoothly as the main edge starts to matter
            j1 = jm[jj, rr]
            jm[jj, rr] = j1 + (1 - np.exp(-j1 / 6)) * (sides[0] + sides[1])
            # a blocked signal goes over the obstacle, so count the leaves along that path
            bent = nu_p[jj, rr] > 0
            if v_s.any() and bent.any():
                q = np.nonzero(bent)[0]; jq = jj[q]
                leaves = (can_top[jq] > ln[q]) & ok[q] & v_s[jq] & ~(gnd[jq] > ln[q])
                veg[rays.start + jq, r0 + rr[q]] = leaves.sum(axis=1) * step
        dif[out] = jm

    # batches write to separate rays, so a few threads are safe
    with ThreadPoolExecutor(max_workers=min(4, max(1, (os.cpu_count() or 2) // 2))) as ex:
        list(ex.map(batch, range(0, n_az, B)))

    # pixels take the nearest ray sample
    theta = np.arctan2(Y - sy, X - sx) % (2 * math.pi)
    j = np.rint(theta / (2 * math.pi) * n_az).astype(int) % n_az
    r = np.clip(np.rint(d2d / step).astype(int) - 1, 0, K - 1)
    close = d2d < step                                        # the site pixel itself
    out = {
        "d2d": d2d,
        "z_tx": z_tx,
        "z_rx": grid.dtm + h_ut,
        "blocked_terrain": np.where(close, False, blk_t[j, r]),
        "blocked_building": np.where(close, False, blk_b[j, r]),
        "veg_depth_m": np.where(close, 0.0, veg[j, r]).astype(float),
        "nu_max": np.where(close, -9.0, nu[j, r]).astype(float),
        "n_obstacles": np.where(close, 0, nob[j, r]),
        "diff_loss_db": np.where(close, 0.0, dif[j, r]).astype(float),
        "indoor": grid.buildings.copy() if grid.has_footprints else np.zeros(grid.shape, bool),
        "in_range": d2d <= r_max,
    }
    return out


def profile(grid: Grid, x1, y1, x2, y2, h_tx, h_rx, step=None):
    """Ground and surface heights along a straight path, for plotting/checking."""
    L = math.hypot(x2 - x1, y2 - y1)
    step = step or grid.res / 2
    s = np.arange(0, L + step / 2, step)
    xs, ys = x1 + (x2 - x1) * s / max(L, 1e-9), y1 + (y2 - y1) * s / max(L, 1e-9)
    return dict(s=s, dtm=grid.sample(grid.dtm, xs, ys), dsm=grid.sample(grid.dsm, xs, ys),
                bld=grid.sample(grid.buildings, xs, ys, fill=0) > 0,
                z_tx=float(grid.sample(grid.dtm, x1, y1)) + h_tx, z_rx=float(grid.sample(grid.dtm, x2, y2)) + h_rx)
