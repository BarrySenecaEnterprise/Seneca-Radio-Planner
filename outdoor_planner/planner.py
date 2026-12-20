# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Seneca Enterprise Ltd. Part of Seneca Radio Planner; see LICENSE.
"""Outdoor private 5G / LTE planner: command line.

  python planner.py doctor
  python planner.py fetch    --postcode "AB1 2CD" --size 4000 --out site/    Environment Agency 1 m LIDAR (England)
  python planner.py run      project.json                  GeoTIFFs + QGIS styles + PNGs + summary.json
  python planner.py profile  project.json --sector S1 --to X Y   path profile plot for checking

project.json (coordinates in the terrain rasters' CRS, e.g. EPSG:27700 British National Grid):
{
  "name": "Port - n77", "dtm": "dtm.tif", "dsm": "dsm.tif",
  "buildings": "buildings.geojson",           # footprints: building vs tree clutter, indoor pixels
  "area": "site_boundary.geojson",             # optional: area to assess for statistics
  "frequency_ghz": 3.9, "resolution_m": 2,
  "o2i_model": "low",                          # low | high | none
  "thresholds": {"rsrp": -105, "sinr": 0, "ul_snr": 0},
  "sites": [{"name": "M1", "x": 412345, "y": 287654, "height_m": 25, "scenario": "UMa",
             "sectors": [{"name": "M1-A", "azimuth_deg": 60, "tilt_deg": 4, "tx_power_dbm": 37,
                          "gain_dbi": 17, "hpbw_h_deg": 65, "hpbw_v_deg": 7,
                          "channel": "n77-3900", "bandwidth_mhz": 100}]}],
  "output": "out"
}
"""
from __future__ import annotations

import argparse
import hashlib
import datetime as _dt
import json
import math
import os
import sys
import tempfile
import zipfile

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine import STATE_NAMES, Z90, ConfigError, Sector, Settings, predict, sector_loss, sector_paths  # noqa: E402
from models import antenna_gain  # noqa: E402

SECTOR_KEYS = {"name", "azimuth_deg", "tilt_deg", "tx_power_dbm", "gain_dbi", "hpbw_h_deg", "hpbw_v_deg",
               "fbr_db", "cable_loss_db", "channel", "tech", "bandwidth_mhz", "scs_khz", "cell"}
SITE_KEYS = {"name", "x", "y", "lat", "lon", "height_m", "scenario", "roof_height_m", "sectors"}


def roof_height(grid, site, x, y, r=1000.0):
    """Typical (median) roof height within r metres of the mast, for the SMa scenario, kept inside the formula's 5-50 m."""
    h = site.get("roof_height_m")
    if h is None:
        X, Y = grid.centres()
        z = (grid.dsm - grid.dtm)[grid.buildings & (np.hypot(X - x, Y - y) <= r)] if grid.has_footprints else np.empty(0)
        z = z[np.isfinite(z) & (z > 2)]
        if not z.size:
            raise ConfigError(f"site {site.get('name')}: SMa needs a typical roof height. No building outlines within "
                              f"{r:.0f} m to measure it from, so give roof_height_m")
        h = round(float(np.clip(np.median(z), 5, 50)), 1)
    return float(h)


# ---------------------------------------------------------------- project loading
def load_project(path):
    base = os.path.dirname(os.path.abspath(path))
    with open(path, encoding="utf-8") as fh:
        cfg = json.load(fh)
    errs = [f"missing '{k}'" for k in ("dtm", "dsm", "frequency_ghz", "sites") if k not in cfg]
    if errs:
        raise ConfigError("project file problems: " + "; ".join(errs))
    f = cfg["frequency_ghz"]
    if not (0.5 <= f <= 100):
        raise ConfigError("frequency_ghz must be within 38.901's 0.5-100 GHz")
    from geo import load_grid
    rp = lambda k: os.path.join(base, cfg[k]) if cfg.get(k) else None
    try:
        grid = load_grid(rp("dtm"), rp("dsm"), rp("buildings"), cfg.get("resolution_m"))
    except (ValueError, OSError) as e:
        raise ConfigError(str(e))
    sectors = []
    for site in cfg["sites"]:
        unknown = set(site) - SITE_KEYS
        if unknown:
            raise ConfigError(f"site {site.get('name')}: unknown keys {sorted(unknown)}")
        x, y = site.get("x"), site.get("y")
        if x is None and "lat" in site:
            from rasterio.warp import transform
            xs, ys = transform("EPSG:4326", grid.crs, [site["lon"]], [site["lat"]])
            x, y = xs[0], ys[0]
        if x is None or y is None:
            raise ConfigError(f"site {site.get('name')}: give x/y (raster CRS) or lat/lon")
        if not grid.contains(x, y):
            raise ConfigError(f"site {site['name']} ({x:.0f}, {y:.0f}) is outside the terrain rasters")
        if site.get("roof_height_m") is not None and site.get("scenario") != "SMa":
            raise ConfigError(f"site {site.get('name')}: roof_height_m is only used with scenario SMa")
        roof = {"roof_height_m": roof_height(grid, site, x, y)} if site.get("scenario") == "SMa" else {}
        for sec in site.get("sectors") or [{"name": site["name"]}]:
            unknown = set(sec) - SECTOR_KEYS
            if unknown:
                raise ConfigError(f"sector {sec.get('name')}: unknown keys {sorted(unknown)}")
            if "tx_power_dbm" not in sec:
                raise ConfigError(f"sector {sec.get('name')}: missing tx_power_dbm")
            kw = dict(sec)
            if kw.get("hpbw_h_deg", 65) in (None, "omni"):
                kw["hpbw_h_deg"] = None
            sectors.append(Sector(site=site["name"], x=float(x), y=float(y), height_m=float(site["height_m"]),
                                  scenario=site.get("scenario", "UMa"), **roof, **kw))
    cal = cfg.get("calibration")
    st = Settings(fc_ghz=f, h_ut=cfg.get("ue_height_m", 1.5), o2i_model=cfg.get("o2i_model", "low"),
                  o2i_depth_m=cfg.get("o2i_depth_m", 5.0), ue_noise_figure_db=cfg.get("ue_noise_figure_db", 7.0),
                  gnb_noise_figure_db=cfg.get("gnb_noise_figure_db", 5.0),
                  interference_allowance_db=float(cfg.get("interference_allowance_db", 3.0)), ue_eirp_dbm=cfg.get("ue_eirp_dbm"), ue_gain_dbi=float(cfg.get("ue_gain_dbi", 0.0)),
                  ul_prb=cfg.get("ul_prb", 10), sigma_floor_db=cfg.get("uncalibrated_sigma_floor_db", 6.0),
                  calibration=cal, clutter_m=cfg.get("clutter_height_m", 2.0), r_max_m=cfg.get("max_range_m"))
    return dict(cfg=cfg, base=base, grid=grid, sectors=sectors, st=st)


class PathCache(dict):
    """Traced paths, kept in the temp folder: changing power, gain, tilt or bandwidth then needs no new tracing.
    Anything that changes the paths (height data, mast position or height, frequency, range, this code) changes the key."""
    KEEP = 20

    def __init__(self, g, st, folder=None):
        super().__init__()
        self.folder = folder or os.path.join(tempfile.gettempdir(), "outdoor-rf-planner-paths")
        h = hashlib.sha1(repr((g.shape, g.x0, g.y0, g.res, g.has_footprints, st.h_ut, st.r_max_m, st.clutter_m, st.fc_ghz)).encode())
        for a in (g.dtm, g.dsm, g.buildings):
            h.update(np.ascontiguousarray(a).tobytes())
        here = os.path.dirname(os.path.abspath(__file__))
        for f in ("terrain.py", "models.py"):
            with open(os.path.join(here, f), "rb") as fh:
                h.update(fh.read())
        self.base = h.hexdigest()

    def _file(self, key):
        return os.path.join(self.folder, hashlib.sha1((self.base + repr(tuple(map(float, key)))).encode()).hexdigest() + ".npz")

    def __contains__(self, key):
        if super().__contains__(key):
            return True
        try:
            with np.load(self._file(key)) as z:
                super().__setitem__(key, {k: z[k] if z[k].ndim else float(z[k]) for k in z.files})
            return True
        except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile):
            return False

    def __setitem__(self, key, p):
        super().__setitem__(key, p)
        try:
            os.makedirs(self.folder, exist_ok=True)
            f = self._file(key)
            np.savez_compressed(f + ".part.npz", **p); os.replace(f + ".part.npz", f)
            old = sorted((os.path.join(self.folder, n) for n in os.listdir(self.folder) if n.endswith(".npz")), key=os.path.getmtime)
            for n in old[:-self.KEEP]:
                os.remove(n)
        except OSError:                                        # no room or no permission: just don't keep it
            pass


def validity_warnings(P):
    g, out = P["grid"], []
    X, Y = g.centres()
    for s in P["sectors"]:
        dmax = float(np.hypot(X - s.x, Y - s.y).max())
        lim = 10_000 if s.scenario == "RMa" else 5_000
        if dmax > lim and not P["st"].r_max_m:
            out.append(f"{s.name}: raster reaches {dmax/1000:.1f} km, beyond 38.901 {s.scenario} validity "
                       f"({lim/1000:.0f} km); set max_range_m")
        if s.scenario == "UMi" and s.height_m > 20:
            out.append(f"{s.name}: UMi (street canyon) is for below-rooftop cells about 10 m high; "
                       f"{s.height_m} m suggests UMa")
        if s.scenario == "UMa" and s.height_m < 15:
            out.append(f"{s.name}: UMa assumes rooftop/mast antennas about 25 m high; {s.height_m} m suggests UMi")
        if s.scenario == "SMa" and not s.height_m > s.roof_height_m:
            out.append(f"{s.name}: SMa is for masts above the roofs; {s.height_m} m is not above the {s.roof_height_m} m roofs")
        if s.scenario == "SMa" and not 10 <= s.height_m:
            out.append(f"{s.name}: SMa is for masts of 10-150 m; {s.height_m} m is outside that")
    if not g.has_footprints:
        out.append("no building footprints: all clutter treated as building (pessimistic), no indoor (O2I) pixels")
    if g.res > 5:
        out.append(f"{g.res:g} m resolution is coarse for line-of-sight between buildings; 1-2 m is better")
    return out


def margin_label(P):
    cal = P["st"].calibration
    if cal and cal.get("sigma_db") is not None:
        return f"Calibrated ({cal.get('survey', 'survey')}): sigma {cal['sigma_db']} dB", False
    return (f"UNCALIBRATED DESIGN ESTIMATE - pessimistic margin 1.28 x 38.901 shadow-fading sigma "
            f"(min {P['st'].sigma_floor_db:g} dB), aiming at 90% if errors are random. Verify by survey."), True


# ---------------------------------------------------------------- run
def _stats(v):
    v = v[np.isfinite(v)]
    if not v.size:
        return None
    return {"min": round(float(v.min()), 1), "p10": round(float(np.percentile(v, 10)), 1),
            "median": round(float(np.median(v)), 1), "p90": round(float(np.percentile(v, 90)), 1)}


def by_distance(g, sectors, ok, use, ring=250):
    """Share of `use` pixels that are `ok`, in rings around the nearest site."""
    X, Y = g.centres()
    d = np.min([np.hypot(X - s.x, Y - s.y) for s in sectors], axis=0)
    out = []
    for lo in np.arange(0, float(d[use].max()) if use.any() else 0, ring):
        m = use & (d >= lo) & (d < lo + ring)
        if m.any():
            out.append({"from_m": int(lo), "to_m": int(lo + ring), "pct": round(100 * float(ok[m].mean()), 1)})
    return out


def hillshade(z, res, az=315, alt=45):
    gy, gx = np.gradient(z, res)
    slope = np.arctan(np.hypot(gx, gy)); aspect = np.arctan2(-gx, gy)
    a, b = np.radians(az), np.radians(alt)
    return np.clip(np.sin(b) * np.cos(slope) + np.cos(b) * np.sin(slope) * np.cos(a - aspect), 0, 1)


def cmd_run(path, quiet=False):
    from geo import area_mask, qml_classes, qml_palette, threshold_classes, write_tif
    P = load_project(path)
    cfg, g, sectors, st = P["cfg"], P["grid"], P["sectors"], P["st"]
    say = (lambda *a: None) if quiet else print
    out = os.path.join(P["base"], cfg.get("output", "out"))
    os.makedirs(out, exist_ok=True)
    for w in validity_warnings(P):
        say("WARNING:", w)
    label, draft = margin_label(P)
    say(f"{g.shape[1]} x {g.shape[0]} px at {g.res:g} m, {len(sectors)} sectors on "
        f"{len({s.site for s in sectors})} sites, {st.fc_ghz} GHz")
    say(label)
    say(f"SINR includes a {st.interference_allowance_db:g} dB interference allowance for masts not in the plan"
        + (" (off)" if st.interference_allowance_db == 0 else ""))
    for n, h in {s.site: s.roof_height_m for s in sectors if s.scenario == "SMa"}.items():
        say(f"{n}: suburban low-rise setting (SMa), typical roof {h:g} m")
    res = predict(g, sectors, st, PathCache(g, st))
    thr = {"rsrp": -105, "sinr": 0, "ul_snr": 0, **cfg.get("thresholds", {})}
    area = area_mask(g, os.path.join(P["base"], cfg["area"]) if cfg.get("area") else None)

    files = []
    for key, fname, unit, step in (("rsrp", "rsrp_dbm", "dBm", 10), ("sinr", "sinr_db", "dB", 5),
                                   ("ul_snr", "ul_snr_db", "dB", 5)):
        tif = os.path.join(out, fname + ".tif")
        write_tif(tif, res[key], g)
        qml_classes(tif[:-4] + ".qml", *threshold_classes(thr[key], step, unit))
        files.append(tif)
    tif = os.path.join(out, "margin_db.tif"); write_tif(tif, res["margin"], g); files.append(tif)
    qml_classes(tif[:-4] + ".qml", [7.7, 9, 10.5, 12, "inf"], ["#f7fbff", "#c6dbef", "#6baed6", "#2171b5", "#08306b"],
                ["<= 7.7 dB", "7.7-9", "9-10.5", "10.5-12", "> 12 dB"], 0.6)
    tif = os.path.join(out, "best_cell.tif"); write_tif(tif, res["best_cell"], g, -1, "int16"); files.append(tif)
    cmap = plt.get_cmap("tab20")
    qml_palette(tif[:-4] + ".qml", [(i, matplotlib.colors.to_hex(cmap(i % 20)), c) for i, c in enumerate(res["cells"])])
    tif = os.path.join(out, "path_state.tif"); write_tif(tif, res["state"], g, 255, "uint8"); files.append(tif)
    qml_palette(tif[:-4] + ".qml", [(0, "#1a9641", "LOS"), (1, "#a6d96a", "LOS through trees"),
                                    (2, "#d7191c", "NLOS building"), (3, "#7b3294", "NLOS terrain")])
    write_sites_geojson(os.path.join(out, "sectors.geojson"), sectors, g.crs)
    for f in files:
        say("  wrote", f)

    # previews
    hs = hillshade(g.dsm, g.res)
    ext = (g.x0, g.x0 + g.shape[1] * g.res, g.y0 - g.shape[0] * g.res, g.y0)
    pngs = []
    for key, title, cm, lim in (("rsrp", "RSRP (dBm)", "turbo", (-125, -60)), ("sinr", "DL SINR (dB)", "viridis", (-5, 30)),
                                ("ul_snr", f"UL SNR (dB), UE {st.ue_eirp_dbm:g} dBm over {st.ul_prb} PRB", "viridis", (-10, 30)),
                                ("state", "Path state of serving sector", None, None)):
        fig, ax = plt.subplots(figsize=(12, 12 * g.shape[0] / g.shape[1]))
        ax.imshow(hs, cmap="gray", extent=ext, alpha=0.9)
        if key == "state":
            from matplotlib.colors import ListedColormap
            data = np.where(res["state"] == 255, np.nan, res["state"].astype(float))
            im = ax.imshow(data, extent=ext, cmap=ListedColormap(["#1a9641", "#a6d96a", "#d7191c", "#7b3294"]),
                           vmin=-0.5, vmax=3.5, alpha=0.55, interpolation="nearest")
            cb = fig.colorbar(im, ax=ax, shrink=0.7, ticks=[0, 1, 2, 3])
            cb.ax.set_yticklabels([STATE_NAMES[i] for i in range(4)])
        else:
            im = ax.imshow(res[key], extent=ext, cmap=cm, vmin=lim[0], vmax=lim[1], alpha=0.6)
            fig.colorbar(im, ax=ax, shrink=0.7, label=title)
            Xc, Yc = g.centres()
            v = np.where(np.isfinite(res[key]), res[key], lim[0] - 50)
            if v.min() < thr[key] < v.max():
                ax.contour(Xc, Yc, v, levels=[thr[key]], colors="white", linewidths=1.2)
        if g.has_footprints:
            ax.contour(*g.centres(), g.buildings.astype(float), levels=[0.5], colors="k", linewidths=0.4)
        if cfg.get("area"):
            ax.contour(*g.centres(), area.astype(float), levels=[0.5], colors="yellow", linewidths=1, linestyles="--")
        for s in sectors:
            ax.plot(s.x, s.y, "w^", ms=10, mec="k")
            if s.hpbw_h_deg:
                L = 0.06 * (ext[1] - ext[0])
                ax.annotate("", (s.x + L * math.sin(math.radians(s.azimuth_deg)), s.y + L * math.cos(math.radians(s.azimuth_deg))),
                            (s.x, s.y), arrowprops=dict(arrowstyle="->", color="w", lw=1.5))
        for site in {s.site: s for s in sectors}.values():
            ax.annotate(site.site, (site.x, site.y), xytext=(6, -12), textcoords="offset points", fontsize=8,
                        bbox=dict(fc="white", alpha=0.7, lw=0))
        ax.set_xlim(ext[0], ext[1]); ax.set_ylim(ext[2], ext[3]); ax.set_aspect("equal")
        ax.ticklabel_format(useOffset=False, style="plain"); ax.tick_params(labelsize=7)
        ax.set_title(f"{cfg.get('name', 'Outdoor plan')} - {title} @ {st.fc_ghz} GHz\n{label}", fontsize=9)
        if draft:
            fig.text(0.45, 0.5, "UNCALIBRATED\nDESIGN ESTIMATE", fontsize=44, color="red", alpha=0.12,
                     ha="center", va="center", rotation=25, weight="bold")
        p = os.path.join(out, f"{key}.png")
        fig.savefig(p, dpi=100, bbox_inches="tight"); plt.close(fig)
        pngs.append(p)

    # statistics over the whole assessed area, outdoor and indoor separately. Pixels with no
    # prediction (beyond max_range_m) count as not covered, not left out
    valid = area
    unpredicted = area & ~np.isfinite(res["rsrp"])
    missing = getattr(g, "missing", None)
    missing = area & missing if missing is not None else np.zeros(g.shape, bool)
    run_warnings = []
    if unpredicted.any():
        run_warnings.append(f"{100 * unpredicted.sum() / max(area.sum(), 1):.1f}% of the assessed area is beyond "
                            "max_range_m and counted as not covered; raise the range or shrink the area")
    if missing.sum() > 0.001 * max(area.sum(), 1):
        run_warnings.append(f"{100 * missing.sum() / max(area.sum(), 1):.1f}% of the assessed area had no LIDAR data "
                            "(water, gaps or tile edges); heights there were filled in, so treat results near those "
                            "spots as unreliable (see lidar_missing.tif)")
    if missing.any():
        tif = os.path.join(out, "lidar_missing.tif"); write_tif(tif, missing.astype("uint8"), g, None, "uint8"); files.append(tif)
    for w in run_warnings:
        say("WARNING:", w)
    groups = {"all": valid, "outdoor": valid & ~res["indoor"], "indoor": valid & res["indoor"]}
    layers = {}
    for gname, m in groups.items():
        if not m.any():
            continue
        d = {"area_m2": round(float(m.sum() * g.res ** 2), 0),
             "pct_not_predicted": round(100 * float(np.mean(~np.isfinite(res["rsrp"][m]))), 1)}
        for key in ("rsrp", "sinr", "ul_snr"):
            v = res[key][m]
            d[key] = {"threshold": thr[key], "pct_at_or_above": round(100 * float(np.mean(v >= thr[key])), 1),
                      **(_stats(v) or {})}
        d["pct_area_by_path_state"] = {STATE_NAMES[i]: round(100 * float(np.mean(res["state"][m] == i)), 1)
                                       for i in range(4)}
        d["pct_area_served_by_cell"] = {c: round(100 * float(np.mean(res["best_cell"][m] == i)), 1)
                                        for i, c in enumerate(res["cells"])}
        layers[gname] = d
    all_ok = valid & (res["rsrp"] >= thr["rsrp"]) & (res["sinr"] >= thr["sinr"]) & (res["ul_snr"] >= thr["ul_snr"])
    rings = by_distance(g, sectors, res["rsrp"] >= thr["rsrp"], groups["outdoor"])
    summary = {
        "project": cfg.get("name", os.path.basename(path)),
        "generated": _dt.datetime.now().isoformat(timespec="seconds"),
        "status": "DRAFT - uncalibrated" if draft else "calibrated",
        "margin_note": label, "margin_db": _stats(res["margin"][valid]),
        "frequency_ghz": st.fc_ghz, "resolution_m": g.res, "crs": g.crs, "ue_height_m": st.h_ut,
        "o2i_model": st.o2i_model, "ue_gain_dbi": st.ue_gain_dbi, "ue_eirp_dbm": st.ue_eirp_dbm, "ul_prb": st.ul_prb,
        "building_footprints": g.has_footprints,
        "warnings": validity_warnings(P) + run_warnings,
        "interference_allowance_db": st.interference_allowance_db,
        "lidar_missing_pct": round(100 * float(missing.sum() / max(area.sum(), 1)), 2),
        "sectors": [{k: getattr(s, k) for k in ("name", "site", "x", "y", "height_m", "scenario", *(["roof_height_m"] if s.scenario == "SMa" else []), "azimuth_deg",
                                                 "tilt_deg", "tx_power_dbm", "gain_dbi", "hpbw_h_deg", "hpbw_v_deg",
                                                 "channel", "bandwidth_mhz", "cell")} | {"eirp_dbm": s.eirp_dbm}
                    for s in sectors],
        "pct_area_all_targets_ok": round(100 * float(all_ok.sum() / max(valid.sum(), 1)), 1),
        "areas": layers,
        "coverage_by_distance": rings,
        "files": [os.path.relpath(p, P["base"]) for p in files + pngs],
    }
    with open(os.path.join(out, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2, default=float)
    for gname, d in layers.items():
        say(f"[{gname:7s}] {d['area_m2']:>9.0f} m2  RSRP>={thr['rsrp']}: {d['rsrp']['pct_at_or_above']:5.1f}%  "
            f"SINR>={thr['sinr']}: {d['sinr']['pct_at_or_above']:5.1f}%  UL SNR>={thr['ul_snr']}: "
            f"{d['ul_snr']['pct_at_or_above']:5.1f}%  (RSRP P10 {d['rsrp']['p10']}, SINR median {d['sinr']['median']})")
    say(f"outdoor area with RSRP>={thr['rsrp']} by distance: " + "  ".join(f"{q['from_m']}-{q['to_m']} m {q['pct']:g}%" for q in rings))
    say(f"RSRP, SINR and uplink all meet target on {summary['pct_area_all_targets_ok']}% of the assessed area")
    say("  wrote", os.path.join(out, "summary.json"))
    return P, res, summary


def write_sites_geojson(path, sectors, crs):
    feats = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [s.x, s.y]},
              "properties": {"sector": s.name, "site": s.site, "height_m": s.height_m, "azimuth_deg": s.azimuth_deg,
                             "tilt_deg": s.tilt_deg, "eirp_dbm": s.eirp_dbm, "channel": s.channel,
                             "cell": s.cell or s.name}} for s in sectors]
    gj = {"type": "FeatureCollection", "features": feats}
    if crs:
        gj["crs"] = {"type": "name", "properties": {"name": crs}}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(gj, fh, indent=1)


# ---------------------------------------------------------------- profile
def cmd_profile(path, sector_name, tx, ty, out_png=None):
    from terrain import profile
    P = load_project(path)
    g, st = P["grid"], P["st"]
    s = next((s for s in P["sectors"] if s.name == sector_name), None)
    if s is None:
        raise ConfigError(f"no sector {sector_name!r}; have {[x.name for x in P['sectors']]}")
    pr = profile(g, s.x, s.y, tx, ty, s.height_m, st.h_ut)
    paths = sector_paths(g, s, st, PathCache(g, st))
    coup, sig, state = sector_loss(g, s, st, paths)
    r, c = (int(round(v)) for v in g.rc(tx, ty))
    L = pr["s"][-1]
    lam = 0.299792458 / st.fc_ghz
    line = pr["z_tx"] + (pr["z_rx"] - pr["z_tx"]) * pr["s"] / max(L, 1e-9)
    f1 = np.sqrt(np.maximum(lam * pr["s"] * (L - pr["s"]) / max(L, 1e-9), 0))
    st_name = STATE_NAMES[int(state[r, c])]
    print(f"{s.name} -> ({tx:.0f}, {ty:.0f}): {L:.0f} m, {st_name}, veg depth {paths['veg_depth_m'][r, c]:.0f} m, "
          f"coupling loss {coup[r, c]:.1f} dB (path loss minus antenna gain), sigma {sig[r, c]:.1f} dB, "
          f"indoor {bool(paths['indoor'][r, c])}")
    fig, ax = plt.subplots(figsize=(12, 4))
    ax.fill_between(pr["s"], 0, pr["dtm"], color="#8c6d46", label="ground (DTM)")
    ax.fill_between(pr["s"], pr["dtm"], pr["dsm"], where=pr["bld"], color="#777777", label="building")
    ax.fill_between(pr["s"], pr["dtm"], pr["dsm"], where=~pr["bld"] & (pr["dsm"] - pr["dtm"] > st.clutter_m),
                    color="#2e8b57", alpha=0.8, label="trees / other clutter")
    ax.plot(pr["s"], line, "r-", lw=1, label="direct path")
    ax.plot(pr["s"], line - 0.6 * f1, "r:", lw=0.8, label="60% first Fresnel zone")
    ax.set_ylim(min(np.nanmin(pr["dtm"]) - 2, line.min() - 2), max(np.nanmax(pr["dsm"]), pr["z_tx"]) + 5)
    ax.set_xlabel("distance from antenna (m)"); ax.set_ylabel("height (m)")
    ax.set_title(f"{s.name} to ({tx:.0f}, {ty:.0f}): {st_name}, coupling loss {coup[r, c]:.1f} dB", fontsize=10)
    ax.legend(fontsize=7, loc="upper right")
    out_png = out_png or os.path.join(P["base"], P["cfg"].get("output", "out"), f"profile_{s.name}.png")
    os.makedirs(os.path.dirname(os.path.abspath(out_png)), exist_ok=True)
    fig.savefig(out_png, dpi=100, bbox_inches="tight"); plt.close(fig)
    print("  wrote", out_png)
    return st_name, float(coup[r, c])


def cmd_fetch(out, size, postcode=None, xy=None):
    """Ground, surface and estimated building outlines for a square centred on the site."""
    import fetch_ea
    try:
        x, y = xy if xy else fetch_ea.postcode_xy(postcode)
        print(f"Centre {x:.0f}, {y:.0f} (EPSG:27700), {size:.0f} m square, Environment Agency LIDAR composite 1 m")
        paths = fetch_ea.fetch(x, y, size, out)
        b = fetch_ea.write_buildings(paths, os.path.join(out, "buildings.geojson"))
    except (ValueError, OSError, KeyError) as e:
        raise ConfigError(f"fetch failed: {e}")
    print(f"  buildings: {b['outlines']} outlines estimated from the LIDAR ({b['building_pct']}% of the area; trees and other "
          f"clutter {b['trees_pct']}%)")
    print(f"  wrote dtm.tif, dsm.tif, dsm_last.tif and buildings.geojson in {out}\n  {fetch_ea.ATTRIBUTION}")
    return x, y, b


def cmd_doctor():
    ok = True
    for m in ("numpy", "matplotlib", "rasterio", "pyproj"):
        try:
            mod = __import__(m)
            print(f"  {m:10s} {getattr(mod, '__version__', 'ok')}")
        except ImportError:
            print(f"  {m:10s} MISSING"); ok = m == "pyproj" and ok
    print("READY" if ok else "NOT READY: pip install numpy matplotlib rasterio")
    return ok


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("doctor")
    r = sub.add_parser("run"); r.add_argument("project")
    q = sub.add_parser("fetch"); w = q.add_mutually_exclusive_group(required=True)
    w.add_argument("--postcode"); w.add_argument("--xy", nargs=2, type=float, metavar=("E", "N"), help="British National Grid")
    q.add_argument("--size", type=float, default=4000, help="side of the square, m"); q.add_argument("--out", default=".")
    p = sub.add_parser("profile"); p.add_argument("project"); p.add_argument("--sector", required=True)
    p.add_argument("--to", nargs=2, type=float, required=True, metavar=("X", "Y")); p.add_argument("--out")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "doctor":
            sys.exit(0 if cmd_doctor() else 1)
        elif a.cmd == "fetch":
            cmd_fetch(a.out, a.size, a.postcode, a.xy)
        elif a.cmd == "run":
            cmd_run(a.project)
        else:
            cmd_profile(a.project, a.sector, a.to[0], a.to[1], a.out)
    except ConfigError as e:
        sys.exit(f"ERROR: {e}")


if __name__ == "__main__":
    main()
