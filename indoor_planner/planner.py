# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Seneca Enterprise Ltd. Part of Seneca Radio Planner; see LICENSE.
"""Indoor RF planner: command line.

  python planner.py doctor                              check libraries / PDF backend
  python planner.py inspect  plan.pdf --scale 100       list drawing styles, draw them coloured
  python planner.py mounting project.json               draw where equipment may go, to agree first
  python planner.py walls    project.json               extract walls only, draw walls.png to check
  python planner.py run      project.json               walls + heatmaps + summary.json
  python planner.py search   project.json --radio AP1   best position for one radio
  python planner.py calibrate project.json survey.csv   compare survey points with the model

project.json:
{
  "name": "Level 2", "pdf": "plan.pdf", "page": 0,
  "scale": 100,                          # drawing scale 1:N (or "m_per_pt": ...)
  "frequency_ghz": 5.5, "grid_m": 0.25, "path_loss_exponent": 2.0,
  "styles": {"stroke=#000000 w=0.85": "cavity_external", ...},
  "radios": [{"name": "AP1", "x": 5, "y": 4, "eirp_dbm": 20, "channel": "36",
              "tech": "wifi", "bandwidth_mhz": 20}, ...],
  "thresholds": {"best_dbm": -67}        # contour drawn on the coverage map
}
Coordinates are metres from the top-left corner of the PDF page.
"""
from __future__ import annotations

import argparse
import math
import csv
import datetime as _dt
import json
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine import ConfigError, Grid, Radio, margin_db, predict  # noqa: E402
from materials import LIBRARY  # noqa: E402
import pdf_walls  # noqa: E402
from pdf_walls import PT_TO_M, door_swings, door_widths, find_doors, extract_walls, raw_segments, render_page, style_summary  # noqa: E402

try:
    from shapely import contains_xy
    from shapely.geometry import LineString, Polygon
    from shapely.ops import unary_union
    HAVE_SHAPELY = True
except ImportError:  # pragma: no cover
    HAVE_SHAPELY = False

WALL_COLOURS = {
    "plasterboard_stud": "#4a90d9", "blockwork_100": "#e8a33d", "brick_102": "#b5523b",
    "brick_215": "#9c3b26", "cavity_external": "#5c2a1a", "concrete_200": "#444444",
    "concrete_300": "#222222", "glass_partition": "#36c5d6", "glazing_double": "#1fa6b8",
    "glazing_irr": "#0b6e7a", "wood_door": "#c9a227", "office_door": "#ff7f0e", "metal": "#d62728",
    "racking": "#8e5bb5",
}
CELLULAR = ("nr", "lte")


def m_per_pt(cfg):
    return cfg.get("m_per_pt") or PT_TO_M * cfg["scale"]


# ---------------------------------------------------------------- doctor
def cmd_doctor():
    import importlib
    print(f"Python {sys.version.split()[0]}")
    ok = True
    for mod, need in (("numpy", True), ("matplotlib", True), ("fitz", False), ("pdfplumber", False),
                      ("shapely", False)):
        try:
            m = importlib.import_module(mod)
            print(f"  {mod:11s} {getattr(m, '__version__', getattr(m, 'VersionBind', 'ok'))}")
        except ImportError:
            print(f"  {mod:11s} MISSING{' (required)' if need else ''}")
            ok &= not need
    has_pdf = pdf_walls.fitz is not None or _importable("pdfplumber")
    print(f"PDF backend: {pdf_walls.BACKEND if has_pdf else 'NONE - install pdfplumber or PyMuPDF'}")
    if not HAVE_SHAPELY:
        print("shapely missing: floor area falls back to 'area_polygon' or the walls' bounding box")
    print("READY" if ok and has_pdf else "NOT READY")
    return ok and has_pdf


def _importable(mod):
    try:
        __import__(mod)
        return True
    except ImportError:
        return False


# ---------------------------------------------------------------- scale check
DOOR_MM = 762                   # narrow internal door, 2'6"
STANDARD_SCALES = (10, 20, 25, 50, 75, 100, 125, 150, 200, 250, 300, 400, 500)


def scale_check(widths_pt, scale=None):
    """Check a drawing scale against its doors.

    The narrowest common door on a plan is usually about 762 mm (2'6"); the rest
    of a commercial building's doors are wider, about 840-1010 mm. So the
    narrowest group, not the average, is compared with 762 mm.
    Returns doors, narrowest_mm / typical_mm at `scale`, implied_scale,
    plausible_scales (best first) and ok (None = too few doors to judge)."""
    w = sorted(x * 25.4 / 72 for x in widths_pt)              # mm on paper
    if w:
        med = float(np.median(w))
        w = [x for x in w if 0.6 * med <= x <= 1.7 * med]     # cupboard doors, gates
    res = {"doors": len(w), "ok": None, "implied_scale": None, "plausible_scales": []}
    if len(w) < 3:
        return res
    med = float(np.median(w))
    small = next((x for x in w if sum(abs(y - x) <= 0.03 * x for y in w) >= 2), w[0])

    def fits(n):
        return 680 <= small * n <= 950 and 680 <= med * n <= 1100
    res["implied_scale"] = round(DOOR_MM / small, 1)
    res["plausible_scales"] = sorted((n for n in STANDARD_SCALES if fits(n)), key=lambda n: abs(math.log(small * n / DOOR_MM)))
    if scale:
        res.update(ok=fits(scale), scale=round(float(scale), 2), narrowest_mm=round(small * scale), typical_mm=round(med * scale))
    return res


def scale_message(c):
    if c["ok"] is None:
        return (f"Door scale check: only {c['doors']} door swings recognised, too few to judge. Check the scale "
                "against a known dimension or a labelled room area.")
    best = " or ".join(f"1:{n}" for n in c["plausible_scales"]) or f"about 1:{c['implied_scale']:g}"
    sizes = f"{c['doors']} doors, narrowest {c['narrowest_mm']} mm, typical {c['typical_mm']} mm at 1:{c['scale']:g}"
    if c["ok"]:
        return f"Door scale check OK: {sizes}."
    return (f"WARNING: the scale looks WRONG. {sizes}; real doors are about 760-1010 mm. The doors suggest {best}. "
            "Confirm with a labelled room area or a known dimension before going on.")


# ---------------------------------------------------------------- inspect
def cmd_inspect(pdf, scale, page, out, backend=None):
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    segs, (w, h) = raw_segments(pdf, page, backend)
    doors = door_widths(segs)
    if scale is None:
        est = scale_check(doors)
        if not est["implied_scale"]:
            raise ConfigError("no --scale given and too few door swings to estimate one; give --scale N")
        scale = (est["plausible_scales"] or [est["implied_scale"]])[0]
        print(f"No scale given: using 1:{scale:g}, ESTIMATED from {est['doors']} doors. Confirm it before planning.")
    mpp = PT_TO_M * scale
    rows = style_summary(segs, mpp)
    print(f"Page {w*mpp:.1f} x {h*mpp:.1f} m at 1:{scale:g}. {len(segs)} line segments, {len(rows)} styles"
          f" (PDF backend {backend or pdf_walls.BACKEND}):\n")
    if not segs:
        print("No vector line work found: this PDF is probably a scan or image. The planner needs a "
              "vector CAD export.")
        return
    print(scale_message(scale_check(doors, scale)) + "\n")
    print(f"{'#':>3}  {'segments':>8}  {'length m':>9}  style")
    for i, (k, n, L) in enumerate(rows):
        print(f"{i:>3}  {n:>8}  {L:>9.1f}  {k}")
    cmap = plt.get_cmap("tab20")
    lines = {}
    for s in segs:
        lines.setdefault(s[0], []).append(((s[1] * mpp, s[2] * mpp), (s[3] * mpp, s[4] * mpp)))
    every = [ln for v in lines.values() for ln in v]
    fig, ax = plt.subplots(figsize=(14, 14 * h / w))
    for i, (k, _, _) in enumerate(rows):
        ax.add_collection(LineCollection(lines[k], colors=[cmap(i % 20)], linewidths=1))
        ax.plot([], [], color=cmap(i % 20), lw=3, label=f"#{i} {k}")
    ax.set_xlim(0, w * mpp); ax.set_ylim(h * mpp, 0); ax.set_aspect("equal")
    ax.legend(fontsize=7, loc="upper left", bbox_to_anchor=(1, 1))
    ax.set_title("Drawing styles (map these to wall materials in project.json)")
    fig.savefig(out, dpi=110, bbox_inches="tight"); plt.close(fig)
    print(f"\nStyle map written to {out} (plot colours only tell styles apart; they are not the drawing's colours)")
    page_png = os.path.splitext(out)[0] + "_page.png"
    img = render_page(pdf, page, backend=backend)
    fig, ax = plt.subplots(figsize=(14, 14 * h / w))
    ax.imshow(img, extent=(0, w * mpp, h * mpp, 0))
    ax.set_xticks(np.arange(0, w * mpp + 0.1, 5)); ax.set_yticks(np.arange(0, h * mpp + 0.1, 5)); ax.grid(alpha=0.3)
    ax.set_title("Drawing as displayed (metres from top-left; planner coordinates use this frame)")
    fig.savefig(page_png, dpi=110, bbox_inches="tight"); plt.close(fig)
    print(f"Rendered drawing with a 5 m grid: {page_png}")
    words = page_text(pdf, page)
    if words:
        print(f"Text on the drawing ({len(words)} items, first 60): " + " | ".join(words[:60]))
    # one image per style too, so similar colours can be told apart
    style_dir = os.path.splitext(out)[0] + "_each"
    os.makedirs(style_dir, exist_ok=True)
    for i, (k, _, _) in enumerate(rows[:20]):
        fig, ax = plt.subplots(figsize=(10, 10 * h / w))
        ax.add_collection(LineCollection(every, colors="#d8d8d8", linewidths=0.5))
        ax.add_collection(LineCollection(lines[k], colors="#d62728", linewidths=1.6))
        ax.set_xlim(0, w * mpp); ax.set_ylim(h * mpp, 0); ax.set_aspect("equal")
        ax.set_title(f"#{i}  {k}", fontsize=9)
        fig.savefig(os.path.join(style_dir, f"style_{i:02d}.png"), dpi=80, bbox_inches="tight"); plt.close(fig)
    print(f"One image per style (top 20) in {style_dir}")


def page_text(pdf, page):
    """Text strings on the page (room names, title block, scale notes)."""
    try:
        if pdf_walls.fitz is not None:
            with pdf_walls.fitz.open(pdf) as d:
                return [b[4].strip().replace("\n", " ") for b in d[page].get_text("blocks") if b[4].strip()]
        import pdfplumber
        with pdfplumber.open(pdf) as d:
            return [ln.strip() for ln in (d.pages[page].extract_text() or "").splitlines() if ln.strip()]
    except Exception as e:  # text is a convenience only
        return [f"(could not read text: {e})"]


# ---------------------------------------------------------------- shared setup
def draw_walls(ax, walls):
    for w in walls:
        lw = 1.0 + 8 * (w.thickness or 0.08)
        ax.plot([w.x1, w.x2], [w.y1, w.y2], color=WALL_COLOURS.get(w.assembly, "k"), lw=lw, solid_capstyle="butt")


class _BoxArea:
    """Stand-in for a shapely polygon when shapely is not installed."""

    def __init__(self, pts, holes=()):
        from matplotlib.path import Path
        self.path = Path(pts)
        self.holes = [Path(h) for h in holes]
        x, y = np.array(pts, float).T
        a = 0.5 * abs(np.dot(x, np.roll(y, 1)) - np.dot(y, np.roll(x, 1)))
        for h in holes:
            hx, hy = np.array(h, float).T
            a -= 0.5 * abs(np.dot(hx, np.roll(hy, 1)) - np.dot(hy, np.roll(hx, 1)))
        self.area = a

    def contains(self, X, Y):
        p = np.column_stack([X.ravel(), Y.ravel()])
        m = self.path.contains_points(p)
        for h in self.holes:
            m &= ~h.contains_points(p)
        return m.reshape(X.shape)


def occupied_area(walls, cfg, gap=0.75):
    """Floor area to assess, as a shapely polygon (metres).

    Explicit "area_polygon" wins. Otherwise the building footprint is traced
    from the walls: union of wall lines, closed over gaps up to 2*gap (doors,
    windows), outer ring of the largest piece. Enclosed courtyards/atria and
    rooms to leave out go in "exclude_polygons".
    """
    if not HAVE_SHAPELY:
        if cfg.get("area_polygon"):
            pts = cfg["area_polygon"]
        else:
            xs = [v for w in walls for v in (w.x1, w.x2)]; ys = [v for w in walls for v in (w.y1, w.y2)]
            pts = [(min(xs), min(ys)), (max(xs), min(ys)), (max(xs), max(ys)), (min(xs), max(ys))]
            print("WARNING: shapely not installed; assessing the walls' bounding box. "
                  "Give 'area_polygon' for an accurate floor area.")
        return _BoxArea(pts, cfg.get("exclude_polygons", []))
    if cfg.get("area_polygon"):
        area = Polygon(cfg["area_polygon"])
    else:
        lines = unary_union([LineString([(w.x1, w.y1), (w.x2, w.y2)]) for w in walls])
        grown = lines.buffer(gap, join_style="mitre")
        parts = list(grown.geoms) if hasattr(grown, "geoms") else [grown]
        biggest = max(parts, key=lambda p: Polygon(p.exterior).area)
        area = Polygon(biggest.exterior).buffer(-gap, join_style="mitre")
    for ex in cfg.get("exclude_polygons", []):
        area = area.difference(Polygon(ex))
    if area.is_empty:
        raise ConfigError("occupied area is empty: check walls / area_polygon")
    return area


def inside_mask(area, grid):
    if isinstance(area, _BoxArea):
        return area.contains(grid.X, grid.Y)
    return contains_xy(area, grid.X, grid.Y)


CEILING_M = 2.4                  # typical room height (8 ft) when none is given


# ---------------------------------------------------------------- mounting areas
MOUNT_STATUS = ("assumed", "confirmed")


def _poly_path(pts):
    from matplotlib.path import Path
    return Path(np.asarray(pts, float))


def mounting_errors(cfg):
    """Problems in the "mounting" entry: {status, confirmed_by, zones: [{name, polygon, z?}], no_go: [{name, polygon}]}."""
    m = cfg.get("mounting")
    if m is None:
        return []
    if not isinstance(m, dict):
        return ["mounting must be an object with 'status', 'zones' and 'no_go'"]
    errors = []
    unknown = sorted(set(m) - {"status", "confirmed_by", "zones", "no_go", "notes"})
    if unknown:
        errors.append(f"mounting: unknown keys {unknown}")
    if m.get("status") not in MOUNT_STATUS:
        errors.append(f"mounting.status must be 'assumed' or 'confirmed', got {m.get('status')!r}")
    if m.get("status") == "confirmed" and not str(m.get("confirmed_by") or "").strip():
        errors.append("mounting.status is 'confirmed' but 'confirmed_by' is empty: say who agreed it and when")
    for key in ("zones", "no_go"):
        for i, e in enumerate(m.get(key, [])):
            where = f"mounting.{key}[{i}]"
            if not isinstance(e, dict) or not e.get("name"):
                errors.append(f"{where}: needs a 'name'"); continue
            try:
                ok = np.asarray(e["polygon"], float).ndim == 2 and np.asarray(e["polygon"]).shape[1] == 2 and len(e["polygon"]) >= 3
            except (KeyError, TypeError, ValueError, IndexError):
                ok = False
            if not ok:
                errors.append(f"{where} ({e['name']}): 'polygon' needs at least three [x, y] points")
            z = e.get("z")
            if z is not None and not (key == "zones" and isinstance(z, (int, float)) and 0.2 <= z <= 60):
                errors.append(f"{where} ({e['name']}): 'z' is the mounting height in an allowed zone, 0.2-60 m")
    return errors


def mount_spot(cfg, x, y):
    """(allowed, zone or None, reason). No zones given: everywhere outside the no-go areas is allowed."""
    m = cfg.get("mounting") or {}
    for e in m.get("no_go", []):
        if _poly_path(e["polygon"]).contains_point((x, y)):
            return False, None, f"in no-go area '{e['name']}'"
    zones = m.get("zones", [])
    for e in zones:
        if _poly_path(e["polygon"]).contains_point((x, y)):
            return True, e, f"in '{e['name']}'"
    return (False, None, "outside every allowed mounting zone") if zones else (True, None, "no zones given")


def mounting_report(cfg):
    """What was agreed about mounting, and any radio that breaks it. Goes into summary.json."""
    m = cfg.get("mounting") or {}
    given = bool(m.get("zones") or m.get("no_go"))
    problems = []
    for rd, r_ in zip(cfg.get("radios", []), make_radios(cfg) if cfg.get("radios") else []):
        ok, zone, why = mount_spot(cfg, r_.x, r_.y)
        if not ok:
            problems.append(f"{r_.name} at ({r_.x:g}, {r_.y:g}) is {why}")
        elif zone and zone.get("z") is not None and abs(r_.z - zone["z"]) > 0.25:
            problems.append(f"{r_.name} is at {r_.z:g} m but '{zone['name']}' was agreed at {zone['z']:g} m")
    return {"status": m.get("status") if given else "not agreed", "confirmed_by": m.get("confirmed_by") if given else None,
            "zones": [z["name"] for z in m.get("zones", [])], "no_go": [z["name"] for z in m.get("no_go", [])],
            "problems": problems}


def print_mounting(rep):
    if rep["status"] == "not agreed":
        print("WARNING: mounting areas have not been agreed. Add 'mounting' to the project before placing radios.")
    elif rep["status"] == "assumed":
        print("WARNING: mounting areas are assumed, not confirmed. Say so in the report.")
    else:
        print(f"Mounting areas confirmed by {rep['confirmed_by']}.")
    for p in rep["problems"]:
        print(f"WARNING: MOUNTING: {p}")


def draw_mounting(ax, cfg, labels=False):
    """Allowed zones green, no-go areas red and hatched."""
    m = cfg.get("mounting") or {}
    for key, col, hatch, name in (("zones", "#1a9850", None, "equipment allowed"), ("no_go", "#d73027", "///", "no equipment")):
        for i, e in enumerate(m.get(key, [])):
            ax.fill(*np.asarray(e["polygon"], float).T, facecolor=col, alpha=0.18, lw=0, zorder=1)
            ax.fill(*np.asarray(e["polygon"], float).T, facecolor="none", edgecolor=col, hatch=hatch, alpha=0.6, lw=1.2,
                    zorder=1, label=None if i else name)
            if labels:
                x, y = np.asarray(e["polygon"], float).mean(axis=0)
                t = e["name"] + (f"\n{e['z']:g} m high" if e.get("z") is not None else "")
                ax.text(x, y, t, ha="center", va="center", fontsize=8, color=col, weight="bold",
                        bbox=dict(fc="white", alpha=0.8, lw=0, pad=1.5), zorder=6)


def cmd_mounting(project_path):
    """Marked-up plan of where equipment may go. Needs only the PDF, the scale and the mounting entry."""
    base = os.path.dirname(os.path.abspath(project_path))
    with open(project_path, encoding="utf-8") as fh:
        cfg = json.load(fh)
    errors = [f"missing '{k}'" for k in ("pdf", "mounting") if k not in cfg] + mounting_errors(cfg)
    if "scale" not in cfg and "m_per_pt" not in cfg:
        errors.append("give 'scale' (1:N); run `inspect` without --scale to estimate it from the doors")
    if errors:
        raise ConfigError("project file problems:\n  - " + "\n  - ".join(errors))
    pdf = os.path.join(base, cfg["pdf"])
    if not os.path.exists(pdf):
        raise ConfigError(f"PDF not found: {pdf}")
    page, mpp, backend = cfg.get("page", 0), m_per_pt(cfg), cfg.get("pdf_backend")
    segs, (pw, ph) = raw_segments(pdf, page, backend)
    print(scale_message(scale_check(door_widths(segs), mpp / PT_TO_M)))
    W, H, m = pw * mpp, ph * mpp, cfg["mounting"]
    rep = mounting_report(cfg)
    print_mounting(rep)
    for key, title in (("zones", "Equipment allowed"), ("no_go", "No equipment")):
        print(f"{title}:")
        for e in m.get(key, []):
            x, y = np.asarray(e["polygon"], float).T
            a = 0.5 * abs(np.dot(x, np.roll(y, 1)) - np.dot(y, np.roll(x, 1)))
            z = f", {e['z']:g} m high" if e.get("z") is not None else ""
            print(f"  {e['name']}: {a:.0f} m2, x {x.min():.1f}-{x.max():.1f}, y {y.min():.1f}-{y.max():.1f}{z}")
        if not m.get(key):
            print("  none listed" + (" (so anywhere outside the no-go areas)" if key == "zones" else ""))
    out_dir = os.path.join(base, cfg.get("output", "output"))
    os.makedirs(out_dir, exist_ok=True)
    fig, ax = plt.subplots(figsize=(14, 14 * H / W))
    ax.imshow(render_page(pdf, page, backend=backend), extent=(0, W, H, 0), alpha=0.7)
    draw_mounting(ax, cfg, labels=True)
    for r in (make_radios(cfg) if cfg.get("radios") else []):
        ax.plot(r.x, r.y, "k^", ms=9, zorder=7)
        ax.annotate(r.name, (r.x, r.y), xytext=(5, 5), textcoords="offset points", fontsize=8, zorder=7)
    ax.set_xlim(0, W); ax.set_ylim(H, 0); ax.set_aspect("equal")
    ax.set_xticks(np.arange(0, W + 0.1, 5)); ax.set_yticks(np.arange(0, H + 0.1, 5)); ax.grid(alpha=0.25)
    if rep["status"] != "not agreed":
        ax.legend(fontsize=8, loc="upper left", bbox_to_anchor=(1, 1))
    note = {"confirmed": f"Confirmed by {rep['confirmed_by']}", "assumed": "ASSUMED: please confirm or mark up"}
    ax.set_title(f"{cfg.get('name', 'Indoor plan')} - where equipment can be mounted\n{note.get(rep['status'], 'NOT AGREED')}", fontsize=11)
    path = os.path.join(out_dir, "mounting.png")
    fig.savefig(path, dpi=110, bbox_inches="tight"); plt.close(fig)
    print(f"  wrote {path}")
    return rep


def validate_config(cfg, need_radios=True):
    errors = mounting_errors(cfg)
    for key in ("pdf", "frequency_ghz", "styles") + (("radios",) if need_radios else ()):
        if key not in cfg:
            errors.append(f"missing '{key}'")
    if "scale" not in cfg and "m_per_pt" not in cfg:
        errors.append("give 'scale' (1:N) or 'm_per_pt'")
    f = cfg.get("frequency_ghz")
    if f is not None and not (isinstance(f, (int, float)) and 0.1 <= f <= 100):
        errors.append(f"frequency_ghz must be 0.1-100, got {f!r}")
    c = cfg.get("ceiling_height_m", CEILING_M)
    if not (isinstance(c, (int, float)) and 1.8 <= c <= 60):
        errors.append(f"ceiling_height_m must be 1.8-60, got {c!r}")
    g, h, d = cfg.get("rx_gain_dbi", 0.0), cfg.get("rx_height_m", 1.0), cfg.get("diffraction", False)
    if isinstance(g, bool) or not (isinstance(g, (int, float)) and -20 <= g <= 30):
        errors.append(f"rx_gain_dbi (the device's antenna gain) must be -20 to 30 dBi, got {g!r}")
    if isinstance(h, bool) or not (isinstance(h, (int, float)) and 0 <= h <= 60):
        errors.append(f"rx_height_m must be 0-60, got {h!r}")
    if cfg.get("doors", "closed") not in ("closed", "open"):
        errors.append(f"doors must be \"closed\" or \"open\", got {cfg['doors']!r}")
    if cfg.get("door_material", DOOR_MATERIAL) not in LIBRARY:
        errors.append(f"unknown door_material {cfg['door_material']!r}; known: {sorted(LIBRARY)}")
    if not isinstance(d, bool):
        errors.append(f"diffraction must be true or false, got {d!r}")
    unknown = sorted({a for a in cfg.get("styles", {}).values() if a not in LIBRARY})
    if unknown:
        errors.append(f"unknown wall assemblies {unknown}; known: {sorted(LIBRARY)}")
    if need_radios and not cfg.get("radios"):
        errors.append("no radios defined")
    if errors:
        raise ConfigError("project file problems:\n  - " + "\n  - ".join(errors))


def margin_policy(cfg):
    """Uncalibrated -> pessimistic margin at 90 % location confidence, marked as draft."""
    cal = cfg.get("calibration")
    if cal and cal.get("sigma_db") is not None:
        sigma = float(cal["sigma_db"])
        # a model that reads high (negative bias: reality weaker) gets the bias
        # added to the margin; a model that reads low is not credited
        extra = max(0.0, -float(cal.get("bias_db", 0.0)))
        m = margin_db(sigma, 0.90) + extra
        note = f" incl. {extra:.1f} dB bias" if extra else ""
        return m, (f"Calibrated ({cal.get('survey', 'survey')}): sigma {sigma:.1f} dB, "
                   f"{m:.1f} dB margin{note} for 90% confidence"), False
    sigma = float(cfg.get("uncalibrated_sigma_db", 6.0))
    m = margin_db(sigma, 0.90)
    return m, (f"UNCALIBRATED DESIGN ESTIMATE - {m:.1f} dB pessimistic margin applied "
               f"(90% confidence, assumed sigma {sigma:.1f} dB). Verify by survey."), True


DOOR_MATERIAL = "office_door"


def shut_doors(walls, segs, mpp, cfg):
    """Doors to add to the walls when "doors" is "closed", and a note for the summary."""
    from matplotlib.path import Path
    if cfg.get("doors", "closed") != "closed":
        return [], {"state": "open", "closed": 0}
    mat = cfg.get("door_material", DOOR_MATERIAL)
    swings = [(r * mpp, np.asarray(c) * mpp, [np.asarray(e) * mpp for e in shut]) for r, c, shut in door_swings(segs)]
    doors, _, _ = find_doors(walls, swings, mat)
    keep = [Path(p) for p in cfg.get("open_door_regions", [])]
    shut = [d for d in doors if not any(p.contains_point(((d.x1 + d.x2) / 2, (d.y1 + d.y2) / 2)) for p in keep)]
    n = sum(d.style == "door swing" for d in shut)
    return shut, {"state": "closed", "closed": len(shut), "from_swings": n, "from_gaps": len(shut) - n,
                  "left_open": len(doors) - len(shut), "swings_on_drawing": len(swings), "material": mat}


def door_message(d, f):
    if d["state"] == "open":
        return "Doors: OPEN (no loss), as this project asks. Closed is the standard setting."
    loss = float(LIBRARY[d["material"]].loss_db(f, 0.0))
    return (f"Doors: {d['closed']} closed as {d['material']} ({loss:.1f} dB each): {d['from_swings']} from the {d['swings_on_drawing']} door "
            f"swings on the drawing, {d['from_gaps']} from door-width gaps in walls" + (f"; {d['left_open']} left open as asked" if d["left_open"] else "") + ".")


def edit_walls(walls, cfg):
    """Manual corrections: change the material of walls whose midpoint is in a
    material_regions polygon [{polygon, assembly, from?}], drop walls whose midpoint is in a remove_wall_regions
    polygon, then add extra_walls [{x1, y1, x2, y2, assembly, thickness?, height?}]."""
    from matplotlib.path import Path
    from pdf_walls import Wall
    for i, e in enumerate(cfg.get("material_regions", [])):
        if e.get("assembly") not in LIBRARY or e.get("from", "metal") not in LIBRARY:
            raise ConfigError(f"material_regions[{i}]: unknown assembly")
        path = Path(e["polygon"])
        for w in walls:
            if e.get("from") in (None, w.assembly) and path.contains_point(((w.x1 + w.x2) / 2, (w.y1 + w.y2) / 2)):
                w.assembly = e["assembly"]
    for poly in cfg.get("remove_wall_regions", []):
        path = Path(poly)
        walls = [w for w in walls if not path.contains_point(((w.x1 + w.x2) / 2, (w.y1 + w.y2) / 2))]
    for i, e in enumerate(cfg.get("extra_walls", [])):
        if e.get("assembly") not in LIBRARY:
            raise ConfigError(f"extra_walls[{i}]: unknown assembly {e.get('assembly')!r}")
        try:
            walls.append(Wall(float(e["x1"]), float(e["y1"]), float(e["x2"]), float(e["y2"]), e["assembly"],
                              e.get("thickness"), "extra_walls", e.get("height")))
        except KeyError as k:
            raise ConfigError(f"extra_walls[{i}]: missing {k}")
    return walls


def load_project(project_path, need_radios=True):
    base = os.path.dirname(os.path.abspath(project_path))
    with open(project_path, encoding="utf-8") as fh:
        cfg = json.load(fh)
    validate_config(cfg, need_radios)
    pdf = os.path.join(base, cfg["pdf"])
    if not os.path.exists(pdf):
        raise ConfigError(f"PDF not found: {pdf}")
    page = cfg.get("page", 0)
    mpp = m_per_pt(cfg)
    backend = cfg.get("pdf_backend")
    walls = extract_walls(pdf, cfg["styles"], mpp, page, pair=cfg.get("pair_double_lines", True), backend=backend,
                          close=cfg.get("close_junctions", True))
    segs, (pw, ph) = raw_segments(pdf, page, backend)
    found = {s[0] for s in segs}
    doors = scale_check(door_widths(segs), mpp / PT_TO_M)
    if doors["ok"] is False:
        print(scale_message(doors))
    ceiling = cfg.get("ceiling_height_m", CEILING_M)
    high = [r.get("name", "?") for r in cfg.get("radios", []) if r.get("z", 0) > ceiling]
    if high:
        print(f"WARNING: radios above the {ceiling:g} m ceiling: {', '.join(high)}. Fine in a taller space such as a "
              "warehouse; otherwise set ceiling_height_m or lower z.")
    missing = [k for k in cfg["styles"] if k not in found]
    if missing:
        print("WARNING: these mapped styles are not in the drawing, so their walls are MISSING: "
              + "; ".join(missing) + ". Re-run `inspect` and copy the style keys exactly.")
    walls = edit_walls(walls, cfg)
    if not walls:
        raise ConfigError("no walls extracted: check the style mapping against `planner.py inspect`")
    shut, door_note = shut_doors(walls, segs, mpp, cfg)
    walls = walls + shut
    return dict(cfg=cfg, base=base, pdf=pdf, page=page, mpp=mpp, backend=backend, walls=walls,
                W=pw * mpp, H=ph * mpp, f=cfg["frequency_ghz"], scale_check=doors, doors=door_note)


def wall_table(walls, f):
    """Per assembly: count, length and the normal-incidence loss actually used.
    Single-material assemblies are modelled at the drawn thickness, so their
    loss can differ from the library's nominal value (both are reported)."""
    by_asm = {}
    for w in walls:
        d = by_asm.setdefault(w.assembly, {"count": 0, "length_m": 0.0, "_loss": [], "_t": set()})
        d["count"] += 1; d["length_m"] += w.length
        asm = LIBRARY[w.assembly].at_thickness(w.thickness)
        d["_loss"].append((w.length, float(asm.loss_db(f, 0.0))))
        if LIBRARY[w.assembly].solid and w.thickness:
            d["_t"].add(int(round(w.thickness * 1000)))
    for a, d in by_asm.items():
        losses = [l for _, l in d.pop("_loss")]
        thick = sorted(d.pop("_t"))
        d["length_m"] = round(d["length_m"], 1)
        d["loss_db_used"] = [round(min(losses), 1), round(max(losses), 1)]
        d["loss_db_library_nominal"] = round(float(LIBRARY[a].loss_db(f, 0.0)), 1)
        if thick:
            d["drawn_thickness_mm"] = thick
    return dict(sorted(by_asm.items()))


def print_wall_table(table):
    for a, d in table.items():
        lo, hi = d["loss_db_used"]
        loss = f"{lo:.1f}" if lo == hi else f"{lo:.1f}-{hi:.1f}"
        extra = f"  (drawn {', '.join(map(str, d['drawn_thickness_mm']))} mm; library nominal " \
                f"{d['loss_db_library_nominal']:.1f} dB)" if "drawn_thickness_mm" in d else ""
        print(f"  {a:18s} {d['count']:4d} walls {d['length_m']:7.1f} m  loss used {loss:>9s} dB{extra}")


def make_radios(cfg):
    radios = []
    ceiling = cfg.get("ceiling_height_m", CEILING_M)
    for r in cfg["radios"]:
        try:
            zone = mount_spot(cfg, r["x"], r["y"])[1] if cfg.get("mounting") and "x" in r and "y" in r else None
            z = zone["z"] if zone and zone.get("z") is not None else round(ceiling - 0.1, 3)   # agreed height, or just below the ceiling
            radios.append(Radio(**{"z": z, **r}))
        except TypeError as e:
            raise ConfigError(f"radio {r.get('name', '?')}: {e}")
    names = [r.name for r in radios]
    if len(set(names)) != len(names):
        raise ConfigError(f"radio names must be unique: {names}")
    return radios


def run_predict(P, radios, grid, margin, rx_cache=None):
    cfg = P["cfg"]
    return predict(radios, P["walls"], grid, P["f"], cfg.get("path_loss_exponent", 2.0),
                   noise_figure_db=cfg.get("noise_figure_db", 7.0), rx_height_m=cfg.get("rx_height_m", 1.0),
                   margin=margin, max_incidence_deg=cfg.get("max_incidence_deg", 80.0), rx_cache=rx_cache,
                   rx_gain_dbi=cfg.get("rx_gain_dbi", 0.0), diffraction=cfg.get("diffraction", False))


def device_note(cfg):
    g = cfg.get("rx_gain_dbi")
    return (f"Device: {cfg.get('rx_height_m', 1.0):g} m above the floor{'' if 'rx_height_m' in cfg else ' (assumed)'}, "
            f"antenna gain {g or 0:g} dBi{'' if g is not None else ' (assumed)'}. "
            f"Signal bending round corners: {'on' if cfg.get('diffraction') else 'off'}.")


def layer_metric(tech, cfg):
    cellular = tech in CELLULAR
    metric = "rsrp" if cellular else "best_dbm"
    thr = cfg.get("thresholds", {}).get(metric, -105 if cellular else -67)
    return metric, thr


# ---------------------------------------------------------------- walls
def cmd_walls(project_path):
    P = load_project(project_path, need_radios=False)
    cfg, walls = P["cfg"], P["walls"]
    out_dir = os.path.join(P["base"], cfg.get("output", "output"))
    os.makedirs(out_dir, exist_ok=True)
    table = wall_table(walls, P["f"])
    print(f"{len(walls)} walls (normal-incidence loss at {P['f']} GHz):")
    print_wall_table(table)
    print(door_message(P["doors"], P["f"]))
    area = occupied_area(walls, cfg)
    print(f"Assessed floor area {area.area:.0f} m2")
    path = draw_wall_check(P, area, out_dir)
    print(f"  wrote {path}")
    return P


def draw_wall_check(P, area, out_dir, radios=()):
    W, H = P["W"], P["H"]
    fig, ax = plt.subplots(figsize=(14, 14 * H / W))
    ax.imshow(render_page(P["pdf"], P["page"], backend=P["backend"]), extent=(0, W, H, 0), alpha=0.3)
    draw_walls(ax, P["walls"])
    draw_mounting(ax, P["cfg"])
    if HAVE_SHAPELY and not isinstance(area, _BoxArea):
        geoms = list(area.geoms) if hasattr(area, "geoms") else [area]
        for g in geoms:
            x, y = g.exterior.xy
            ax.plot(x, y, ":", color="#2ca02c", lw=0.8, zorder=0)
    for a in sorted({w.assembly for w in P["walls"]}):
        ax.plot([], [], color=WALL_COLOURS.get(a, "k"), lw=4, label=a)
    ax.plot([], [], ":", color="#2ca02c", label="assessed area (traced inside the walls)")
    for r in radios:
        ax.plot(r.x, r.y, "k^", ms=9)
        ax.annotate(r.name, (r.x, r.y), xytext=(5, 5), textcoords="offset points", fontsize=8)
    ax.set_xlim(0, W); ax.set_ylim(H, 0); ax.set_aspect("equal")
    ax.legend(fontsize=8, loc="upper left", bbox_to_anchor=(1, 1))
    ax.set_title("Extracted walls by material (check against the drawing)")
    # 5 m grid to read coordinates off
    ax.set_xticks(np.arange(0, W + 0.1, 5)); ax.set_yticks(np.arange(0, H + 0.1, 5))
    ax.grid(alpha=0.25)
    path = os.path.join(out_dir, "walls.png")
    fig.savefig(path, dpi=110, bbox_inches="tight"); plt.close(fig)
    return path


# ---------------------------------------------------------------- run
def _pct(v, q):
    return round(float(np.nanpercentile(v, q)), 1)


def cmd_run(project_path):
    P = load_project(project_path)
    cfg, walls, f, W, H = P["cfg"], P["walls"], P["f"], P["W"], P["H"]
    out_dir = os.path.join(P["base"], cfg.get("output", "output"))
    os.makedirs(out_dir, exist_ok=True)

    table = wall_table(walls, f)
    print(f"{len(walls)} walls (normal-incidence loss at {f} GHz):")
    print_wall_table(table)

    radios = make_radios(cfg)
    mounting = mounting_report(cfg)
    print_mounting(mounting)
    grid = Grid(W, H, cfg.get("grid_m", 0.25))
    margin, label, draft = margin_policy(cfg)
    print(label)
    print(device_note(cfg))
    print(door_message(P["doors"], f))
    res = run_predict(P, radios, grid, margin)

    area = occupied_area(walls, cfg)
    inside = inside_mask(area, grid)
    print(f"Assessed floor area {area.area:.0f} m2")
    images = [draw_wall_check(P, area, out_dir, radios)]

    bg = render_page(P["pdf"], P["page"], backend=P["backend"])
    multi = len(res["layers"]) > 1
    summary_layers = {}
    for tech, L in res["layers"].items():
        for k in ("best_dbm", "sinr", "snr", "rsrp"):
            if k in L:
                L[k] = np.where(inside, L[k], np.nan)
        cellular = tech in CELLULAR
        metric, thr = layer_metric(tech, cfg)
        panels = [("best_dbm", "Best-server channel power (dBm)", "turbo", (-95, -30)),
                  ("sinr", "SINR (dB)", "viridis", (-5, 40))]
        if cellular:
            panels.insert(1, ("rsrp", "RSRP estimate (dBm)", "turbo", (-125, -60)))
        for key, title, cm, (vmin, vmax) in panels:
            fig, ax = plt.subplots(figsize=(14, 14 * H / W))
            ax.imshow(bg, extent=(0, W, H, 0), alpha=0.35)
            im = ax.imshow(L[key], extent=grid.extent, cmap=cm, vmin=vmin, vmax=vmax, alpha=0.75)
            draw_walls(ax, walls)
            if key == metric and np.nanmin(L[key]) < thr < np.nanmax(L[key]):
                cs = ax.contour(grid.xs, grid.ys, L[key], levels=[thr], colors="white", linewidths=1.5)
                ax.clabel(cs, fmt=f"{thr} dBm", fontsize=8)
            for r in radios:
                if r.tech != tech:
                    continue
                ax.plot(r.x, r.y, "w^", ms=11, mec="k")
                ax.annotate(f"{r.name}\nch {r.channel}", (r.x, r.y), xytext=(6, 6), textcoords="offset points",
                            fontsize=8, color="k", bbox=dict(fc="white", alpha=0.7, lw=0))
            ax.set_xlim(0, W); ax.set_ylim(H, 0); ax.set_aspect("equal")
            fig.colorbar(im, ax=ax, shrink=0.7, label=title)
            ax.set_title(f"{cfg.get('name', 'Indoor plan')} - {tech.upper()} {title} @ {f} GHz\n{label}", fontsize=10)
            if draft:
                fig.text(0.45, 0.5, "UNCALIBRATED\nDESIGN ESTIMATE", fontsize=46, color="red", alpha=0.12,
                         ha="center", va="center", rotation=25, weight="bold")
            name = f"{tech}_{key}.png" if multi else f"{key}.png"
            path = os.path.join(out_dir, name)
            fig.savefig(path, dpi=110, bbox_inches="tight"); plt.close(fig)
            images.append(path)
            print(f"  wrote {path}")

        v = L[metric][inside]
        s = L["sinr"][inside]
        pct = 100 * np.mean(v >= thr)
        served = {c: round(100 * float(np.mean(L["best_cell"][inside] == ci)), 1) for ci, c in enumerate(L["cells"])}
        summary_layers[tech] = {
            "metric": metric, "threshold_dbm": thr,
            "pct_area_at_or_above_threshold": round(float(pct), 1),
            "metric_dbm": {"min": round(float(np.min(v)), 1), "p10": _pct(v, 10), "median": _pct(v, 50),
                           "p90": _pct(v, 90)},
            "sinr_db": {"min": round(float(np.min(s)), 1), "p10": _pct(s, 10), "median": _pct(s, 50)},
            "pct_area_sinr": {f">={t}dB": round(100 * float(np.mean(s >= t)), 1) for t in (0, 10, 20)},
            "pct_area_served_by_cell": served,
        }
        print(f"[{tech}] floor area at or above {thr} dBm ({metric}, after margin): {pct:.1f}%")
        print(f"[{tech}] SINR after margin: 10th percentile {np.percentile(s, 10):.1f} dB, median {np.median(s):.1f} dB")

    summary = {
        "project": cfg.get("name", os.path.splitext(os.path.basename(project_path))[0]),
        "generated": _dt.datetime.now().isoformat(timespec="seconds"),
        "status": "DRAFT - uncalibrated" if draft else "calibrated",
        "margin_db": round(margin, 2), "margin_note": label,
        "frequency_ghz": f, "grid_m": grid.res, "rx_height_m": cfg.get("rx_height_m", 1.0),
        "rx_gain_dbi": cfg.get("rx_gain_dbi", 0.0), "device_assumed": [k for k in ("rx_height_m", "rx_gain_dbi") if k not in cfg],
        "diffraction": cfg.get("diffraction", False), "doors": P["doors"],
        "ceiling_height_m": cfg.get("ceiling_height_m", CEILING_M), "ceiling_height_assumed": "ceiling_height_m" not in cfg,
        "path_loss_exponent": cfg.get("path_loss_exponent", 2.0), "scale_check": P["scale_check"],
        "pdf": cfg["pdf"], "page": P["page"], "pdf_backend": P["backend"] or pdf_walls.BACKEND,
        "assessed_area_m2": round(float(area.area), 1),
        "mounting": mounting,
        "walls": table,
        "radios": [{"z": r_.z, **r} for r, r_ in zip(cfg["radios"], make_radios(cfg))],
        "layers": summary_layers,
        "images": [os.path.relpath(p, P["base"]) for p in images],
    }
    spath = os.path.join(out_dir, "summary.json")
    with open(spath, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
    print(f"  wrote {spath}")
    return walls, grid, res


# ---------------------------------------------------------------- search
def cmd_search(project_path, radio_name, step=1.0, grid_m=0.5, objective="p10", top=5, min_wall_m=0.3,
               min_cover=None, min_sep_m=2.0):
    """Try one radio at every `step` m inside the floor area, others fixed.

    Only places allowed by the project's "mounting" entry are tried, at the
    height agreed for that zone.

    objective: p10   - 10th percentile of the layer metric (RSRP / channel power)
               cover - % of area at or above the threshold
               sinr  - 10th percentile SINR (use when co-channel neighbours exist)
    """
    P = load_project(project_path)
    cfg = P["cfg"]
    if cfg.get("diffraction"):
        cfg["diffraction"] = False            # seconds per position on a big plan, and it barely moves the ranking
        print("Search leaves out signal bending round corners, to stay quick: its figures are slightly low. `run` includes it.")
    radios = make_radios(cfg)
    k = next((i for i, r in enumerate(radios) if r.name == radio_name), None)
    if k is None:
        raise ConfigError(f"no radio named {radio_name!r}; have {[r.name for r in radios]}")
    tech = radios[k].tech
    metric, thr = layer_metric(tech, cfg)
    grid = Grid(P["W"], P["H"], grid_m)
    margin, label, _ = margin_policy(cfg)
    area = occupied_area(P["walls"], cfg)
    inside = inside_mask(area, grid)

    print_mounting(dict(mounting_report(cfg), problems=[]))
    wa = np.array([[w.x1, w.y1, w.x2, w.y2] for w in P["walls"]])

    def usable(x, y):
        if not mount_spot(cfg, x, y)[0]:
            return False
        dx, dy = wa[:, 2] - wa[:, 0], wa[:, 3] - wa[:, 1]       # keep candidates off the wall line itself
        t = np.clip(((x - wa[:, 0]) * dx + (y - wa[:, 1]) * dy) / np.maximum(dx * dx + dy * dy, 1e-9), 0, 1)
        if np.min(np.hypot(wa[:, 0] + t * dx - x, wa[:, 1] + t * dy - y)) < min_wall_m:
            return False
        return all(math.hypot(x - o.x, y - o.y) >= min_sep_m for o in radios if o.name != radio_name and o.tech == tech)

    def candidates(spacing):
        cg = Grid(P["W"], P["H"], spacing); m = inside_mask(area, cg)
        return [(float(x), float(y)) for x, y in zip(cg.X[m], cg.Y[m])]

    spots = [c for c in candidates(step) if usable(*c)]
    missed = [z for z in (cfg.get("mounting") or {}).get("zones", []) if not any(_poly_path(z["polygon"]).contains_point(c) for c in spots)]
    if missed:                                                  # small zones can fall between the grid points
        fine = candidates(min(step, 0.25))
        for z in missed:
            mid = np.asarray(z["polygon"], float).mean(axis=0); path = _poly_path(z["polygon"])
            near = [c for c in sorted(fine, key=lambda c: math.hypot(c[0] - mid[0], c[1] - mid[1])) if path.contains_point(c) and usable(*c)]
            if near:
                spots.append(near[0])
            else:
                print(f"NOTE: no usable position in mounting zone '{z['name']}' (too near a wall or another radio, or outside the floor area)")
    if not spots:
        raise ConfigError("no candidate positions: check the mounting zones and the floor area, or reduce --step")
    xs, ys = np.array(spots).T
    print(f"Searching {len(xs)} positions for {radio_name} ({tech}), objective {objective}, {label}")

    cache, rows = {}, []
    base = radios[k]
    for x, y in zip(xs, ys):
        zone = mount_spot(cfg, x, y)[1]
        z = zone["z"] if zone and zone.get("z") is not None else base.z
        radios[k] = Radio(**{**cfg["radios"][k], "x": float(x), "y": float(y), "z": z})
        L = run_predict(P, radios, grid, margin, cache)["layers"][tech]
        v = L[metric][inside]; s = L["sinr"][inside]
        rows.append((float(x), float(y), float(np.percentile(v, 10)), float(100 * np.mean(v >= thr)),
                     float(np.percentile(s, 10)), float(np.median(v)), z))
        cache.pop((float(x), float(y), radios[k].z, radios[k].eirp_dbm), None)
    radios[k] = base
    col = {"p10": 2, "cover": 3, "sinr": 4}[objective]
    rows.sort(key=lambda r: (-r[col], -r[2]))
    if min_cover is not None:
        ok = [r for r in rows if r[3] >= min_cover]
        if not ok:
            best_cov = max(r[3] for r in rows)
            print(f"No position reaches {min_cover}% coverage (best {best_cov:.1f}%); showing all positions.")
        else:
            rows = ok + [r for r in rows if r[3] < min_cover]
            print(f"{len(ok)} positions reach {min_cover}% coverage; ranked by {objective} among those.")
    print(f"\n{'x m':>6} {'y m':>6} {'z m':>5} {metric+' P10':>12} {'% >= '+str(thr):>10} {'SINR P10':>9} {metric+' med':>11}")
    for r in rows[:top]:
        print(f"{r[0]:6.1f} {r[1]:6.1f} {r[6]:5.1f} {r[2]:12.1f} {r[3]:10.1f} {r[4]:9.1f} {r[5]:11.1f}")
    cur = next((r for r in rows if abs(r[0] - base.x) < step / 2 and abs(r[1] - base.y) < step / 2), None)
    if cur:
        print(f"(current position {base.x}, {base.y} scores {cur[col]:.1f})")

    out_dir = os.path.join(P["base"], cfg.get("output", "output"))
    os.makedirs(out_dir, exist_ok=True)
    fig, ax = plt.subplots(figsize=(14, 14 * P["H"] / P["W"]))
    ax.imshow(render_page(P["pdf"], P["page"], backend=P["backend"]), extent=(0, P["W"], P["H"], 0), alpha=0.35)
    draw_walls(ax, P["walls"])
    draw_mounting(ax, cfg)
    arr = np.array(rows)
    sc = ax.scatter(arr[:, 0], arr[:, 1], c=arr[:, col], cmap="RdYlGn", s=60 * step ** 2, marker="s", alpha=0.8)
    best = rows[0]
    ax.plot(best[0], best[1], "k*", ms=18, mfc="yellow")
    for r in radios:
        if r.name != radio_name:
            ax.plot(r.x, r.y, "w^", ms=10, mec="k")
    fig.colorbar(sc, ax=ax, shrink=0.7, label={"p10": f"{metric} P10 (dBm)", "cover": f"% area >= {thr} dBm",
                                               "sinr": "SINR P10 (dB)"}[objective])
    ax.set_xlim(0, P["W"]); ax.set_ylim(P["H"], 0); ax.set_aspect("equal")
    ax.set_title(f"Position search for {radio_name}: best ({best[0]:.1f}, {best[1]:.1f})\n{label}", fontsize=10)
    path = os.path.join(out_dir, f"search_{radio_name}.png")
    fig.savefig(path, dpi=100, bbox_inches="tight"); plt.close(fig)
    print(f"  wrote {path}")
    return rows


# ---------------------------------------------------------------- calibrate
def cmd_calibrate(project_path, survey_csv, tech=None, survey_name=None):
    """Compare survey measurements with the UNMARGINED prediction.

    survey CSV columns: x, y, measured_dbm, optional point (label).
    measured_dbm is RSSI / channel power for Wi-Fi and RSRP for NR / LTE, taken
    at roughly rx_height_m with the radios as configured in the project.
    """
    P = load_project(project_path)
    cfg = P["cfg"]
    radios = make_radios(cfg)
    with open(survey_csv, newline="", encoding="utf-8-sig") as fh:
        rows = [r for r in csv.DictReader(fh) if (r.get("measured_dbm") or "").strip()]
    if not rows:
        raise ConfigError("survey CSV needs columns x, y, measured_dbm with at least one value")
    techs = sorted({r.tech for r in radios})
    tech = tech or (techs[0] if len(techs) == 1 else None)
    if tech not in techs:
        raise ConfigError(f"give --tech, one of {techs}")
    metric, _ = layer_metric(tech, cfg)
    g = Grid(1, 1, 1.0)
    g.X = np.array([[float(r["x"]) for r in rows]]); g.Y = np.array([[float(r["y"]) for r in rows]])
    pred = run_predict(P, radios, g, 0.0)["layers"][tech][metric][0]
    meas = np.array([float(r["measured_dbm"]) for r in rows])
    d = meas - pred                     # + : reality stronger than the model
    n, bias, sd = len(d), float(np.mean(d)), float(np.std(d, ddof=1)) if len(d) > 1 else float("nan")
    rmse = float(np.sqrt(np.mean(d ** 2)))
    print(f"{n} survey points vs unmargined {metric} prediction ({tech}, {cfg['frequency_ghz']} GHz)")
    print(f"  bias {bias:+.1f} dB (+ = measured stronger than model)   sigma {sd:.1f} dB   RMSE {rmse:.1f} dB")
    order = np.argsort(-np.abs(d))
    print("  largest differences:")
    for k in order[:8]:
        label = rows[k].get("point") or f"({rows[k]['x']}, {rows[k]['y']})"
        print(f"    {label:16s} measured {meas[k]:7.1f}  model {pred[k]:7.1f}  diff {d[k]:+5.1f}")
    warnings = []
    if n < 20:
        warnings.append(f"only {n} points: collect at least 20, spread across different wall situations")
    if abs(bias) > 3:
        warnings.append(f"bias {bias:+.1f} dB is large: re-check the wall materials and radio settings "
                        "(EIRP, height, channel) before trusting a sigma")
    for w in warnings:
        print(f"  WARNING: {w}")
    out_dir = os.path.join(P["base"], cfg.get("output", "output"))
    os.makedirs(out_dir, exist_ok=True)
    rpath = os.path.join(out_dir, "calibration_points.csv")
    with open(rpath, "w", newline="", encoding="utf-8") as fh:
        wtr = csv.writer(fh)
        wtr.writerow(["point", "x", "y", "measured_dbm", "model_dbm", "diff_db"])
        for r, m_, p_, d_ in zip(rows, meas, pred, d):
            wtr.writerow([r.get("point", ""), r["x"], r["y"], m_, round(float(p_), 1), round(float(d_), 1)])
    suggestion = {"sigma_db": round(sd, 1), "bias_db": round(bias, 1),
                  "survey": survey_name or os.path.basename(survey_csv), "points": n}
    print(f"  wrote {rpath}")
    print("Suggested project entry (only use if the warnings above are resolved):")
    print('  "calibration": ' + json.dumps(suggestion))
    return suggestion, warnings


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("doctor")
    a = sub.add_parser("inspect"); a.add_argument("pdf"); a.add_argument("--scale", type=float, help="1:N; estimated from the doors if omitted")
    a.add_argument("--page", type=int, default=0); a.add_argument("--out", default="styles.png")
    a.add_argument("--backend", choices=["pymupdf", "pdfplumber"])
    b = sub.add_parser("run"); b.add_argument("project")
    c = sub.add_parser("walls"); c.add_argument("project")
    m = sub.add_parser("mounting"); m.add_argument("project")
    d = sub.add_parser("search"); d.add_argument("project"); d.add_argument("--radio", required=True)
    d.add_argument("--step", type=float, default=1.0, help="candidate spacing, m")
    d.add_argument("--grid", type=float, default=0.5, help="prediction grid during search, m")
    d.add_argument("--objective", choices=["p10", "cover", "sinr"], default="p10")
    d.add_argument("--top", type=int, default=5)
    d.add_argument("--min-cover", type=float, help="only rank positions reaching this %% coverage first")
    d.add_argument("--min-sep", type=float, default=2.0, help="keep at least this far (m) from other radios")
    e = sub.add_parser("calibrate"); e.add_argument("project"); e.add_argument("survey_csv")
    e.add_argument("--tech", choices=["wifi", "nr", "lte"]); e.add_argument("--name", help="survey name/date")
    args = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):                   # CAD layer names can be in any language
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        if args.cmd == "doctor":
            sys.exit(0 if cmd_doctor() else 1)
        elif args.cmd == "inspect":
            cmd_inspect(args.pdf, args.scale, args.page, args.out, args.backend)
        elif args.cmd == "mounting":
            cmd_mounting(args.project)
        elif args.cmd == "walls":
            cmd_walls(args.project)
        elif args.cmd == "calibrate":
            cmd_calibrate(args.project, args.survey_csv, args.tech, args.name)
        elif args.cmd == "search":
            cmd_search(args.project, args.radio, args.step, args.grid, args.objective, args.top,
                       min_cover=args.min_cover, min_sep_m=args.min_sep)
        else:
            cmd_run(args.project)
    except ConfigError as e:
        sys.exit(f"ERROR: {e}")


if __name__ == "__main__":
    main()
