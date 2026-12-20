# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Seneca Enterprise Ltd. Part of Seneca Radio Planner; see LICENSE.
"""Checks of the planner against independent calculations and known-bad inputs.

Run:  python tests/test_engine.py
Each check prints PASS/FAIL; exit code is non-zero if any fail.
"""
import json, math, os, sys, tempfile
import numpy as np
try:
    import fitz  # only needed to generate test PDFs
except ImportError:
    fitz = None

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from engine import ConfigError, Grid, Radio, margin_db, predict, wall_loss_grid
from materials import LIBRARY, complex_permittivity
from pdf_walls import PT_TO_M, Wall, _pair_double_lines, extract_walls
from planner import occupied_area
import pdf_walls


def _has(mod):
    try:
        __import__(mod); return True
    except ImportError:
        return False

TMP = tempfile.mkdtemp()
results = []


def check(name, ok, detail=""):
    results.append(bool(ok))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""))


def near(name, got, want, tol):
    check(name, abs(got - want) <= tol, f"got {got:.3f}, expected {want:.3f} +/-{tol}")


def point_grid(pts):
    g = Grid(1, 1, 1.0)
    g.X = np.array([[p[0] for p in pts]], float); g.Y = np.array([[p[1] for p in pts]], float)
    return g


def fspl(d, f_ghz):  # independent textbook form
    return 20 * math.log10(d / 1000) + 20 * math.log10(f_ghz * 1000) + 32.45


def rx_of(radios, walls, pts, f, **kw):
    return predict(radios, walls, point_grid(pts), f, **kw)["rx"]


print("--- propagation basics")
ap = Radio("A", 0, 0, 20, "1", z=1.0)            # same height as receiver -> 2D distances
for d in (1, 5, 20, 50):
    near(f"free space {d} m @5.5 GHz", float(rx_of([ap], [], [(d, 0)], 5.5)[0, 0, 0]), 20 - fspl(d, 5.5), 0.05)
near("1 m loss = 3GPP 38.901 InH-LOS intercept (32.4+20log f)",
     float(20 - rx_of([ap], [], [(1, 0)], 3.9)[0, 0, 0]), 32.4 + 20 * math.log10(3.9), 0.1)
high = Radio("H", 0, 0, 20, "1", z=3.0)
near("heights: directly under a 3 m AP, 1 m client = free space over 2 m",
     float(rx_of([high], [], [(0, 0)], 5.5)[0, 0, 0]), 20 - fspl(2.0, 5.5), 0.05)

print("--- wall physics (independent transfer-matrix solver)")
def tmm_power(eta, t, f_ghz, theta, pol):
    """Characteristic-matrix method for one slab in air (Born & Wolf), independent of materials.py."""
    k0 = 2 * math.pi * f_ghz * 1e9 / 299_792_458.0
    s2 = math.sin(theta) ** 2
    kz0 = k0 * math.cos(theta)
    kz1 = k0 * np.sqrt(eta - s2 + 0j)
    if pol == "TE":
        Y0, Y1 = kz0, kz1
    else:
        Y0, Y1 = k0 ** 2 / kz0, eta * k0 ** 2 / kz1
    d = kz1 * t
    m11, m12 = np.cos(d), 1j * np.sin(d) / Y1
    m21, m22 = 1j * Y1 * np.sin(d), np.cos(d)
    tc = 2 * Y0 / (Y0 * m11 + Y0 * Y0 * m12 + m21 + Y0 * m22)
    return abs(tc) ** 2
from materials import slab_power_transmission
worst = 0
for mat, t in (("concrete", 0.2), ("glass", 0.012), ("plasterboard", 0.0125), ("brick", 0.102)):
    for f in (2.4, 3.9, 5.5):
        eta = complex_permittivity(mat, f)
        for deg in (0, 30, 60, 75):
            th = math.radians(deg)
            mine = float(slab_power_transmission(eta, t, f, np.array(th)))
            ref = (tmm_power(eta, t, f, th, "TE") + tmm_power(eta, t, f, th, "TM")) / 2
            worst = max(worst, abs(10 * math.log10(mine) - 10 * math.log10(ref)))
near("slab model vs independent transfer-matrix solver (worst dB diff)", worst, 0.0, 0.01)
for f in (1.8, 3.9, 5.5):
    near(f"200 mm concrete vs 3GPP 38.901 concrete (5+4f) @{f} GHz (rough cross-check)",
         float(LIBRARY["concrete_200"].loss_db(f, 0.0)), 5 + 4 * f, 2.0)
g = point_grid([(10, 0)])
wall = [Wall(5, -10, 5, 10, "concrete_200", 0.2)]
near("one wall at normal incidence costs its material loss",
     float(rx_of([ap], [], [(10, 0)], 3.9)[0, 0, 0] - rx_of([ap], wall, [(10, 0)], 3.9)[0, 0, 0]),
     float(LIBRARY["concrete_200"].loss_db(3.9, 0.0)), 0.01)

print("--- crossing counting")
one = [Wall(5, -5, 5, 5, "metal")]
split = [Wall(5, -5, 5, 0, "metal"), Wall(5, 0, 5, 5, "metal")]
near("wall split exactly where the ray crosses is charged once", float(wall_loss_grid(ap, split, g, 3.9)[0][0, 0]),
     float(wall_loss_grid(ap, one, g, 3.9)[0][0, 0]), 0.01)
diag = [Wall(4, 4, 6, 4, "plasterboard_stud"), Wall(6, 4, 6, 6, "plasterboard_stud")]
near("diagonal ray through a corner joint counts as one crossing",
     float(wall_loss_grid(ap, diag, point_grid([(9, 6)]), 5.5)[1][0, 0]), 1.0, 1e-9)
block = [Wall(18, 3.3, 18, 9.1, "concrete_200", 0.2), Wall(17.9, 9, 20, 9, "concrete_200", 0.2)]
for src in [(12, 16), (13.5, 14.25), (9, 19.5)]:   # rays aimed exactly through the overlapping corner (18, 9)
    s = Radio("s", *src, 20, "1", z=1.0)
    dx, dy = 18 - src[0], 9 - src[1]
    tgt = (18 + 0.5 * dx, 9 + 0.5 * dy)
    near(f"ray from {src} through overlapping corner block counts once",
         float(wall_loss_grid(s, block, point_grid([tgt]), 3.9)[1][0, 0]), 1.0, 1e-9)
near("two separate walls 1 m apart still count twice",
     float(wall_loss_grid(ap, [Wall(4, -5, 4, 5, "metal"), Wall(5, -5, 5, 5, "metal")], g, 3.9)[1][0, 0]), 2.0, 1e-9)
dup = [Wall(5, -5, 5, 5, "metal"), Wall(5, -5, 5, 5, "metal")]
from pdf_walls import _dedupe
check("exact duplicate walls removed", len(_dedupe(dup)) == 1)

print("--- double-line pairing")
w, res, _ = _pair_double_lines(np.array([[0, 0, 10, 0], [2, 0.2, 8, 0.2]], float), 0.04, 0.6)
kept = sorted(round(r[2] - r[0], 3) for r in res if r[1] == 0)
check("faces 0-10 m & 2-8 m: paired 2-8 m, leftovers 0-2 and 8-10 kept",
      len(w) == 1 and abs(w[0][0] - 2) < 1e-6 and abs(w[0][2] - 8) < 1e-6 and kept == [2.0, 2.0], f"walls {w}, leftovers {kept}")
w, res, _ = _pair_double_lines(np.array([[0, 0, 10, 0], [0, 0.2, 4, 0.2], [6, 0.2, 10, 0.2]], float), 0.04, 0.6)
check("one long face pairs with two short faces", len(w) == 2, f"{len(w)} walls")
w, _, _ = _pair_double_lines(np.array([[0, 0, 10, 0], [0, 0.05, 10, 0.45]], float), 0.04, 0.6)
check("diverging lines (0.05 -> 0.45 m apart) are not a wall", len(w) == 0)

print("--- PDF extraction")
cfg = json.load(open(os.path.join(ROOT, "examples", "project_wifi.json")))
walls = extract_walls(os.path.join(ROOT, "examples", "test_office.pdf"), cfg["styles"], PT_TO_M * 100)
truth = json.load(open(os.path.join(ROOT, "examples", "ground_truth.json")))
def end_err(w, t):
    """Endpoint error, allowing an end to run on by up to 0.16 m along the wall
    (junction closing extends walls to the centreline of the wall they meet)."""
    tx, ty = t["x2"] - t["x1"], t["y2"] - t["y1"]; tl = math.hypot(tx, ty)
    ux, uy = tx / tl, ty / tl
    def end(px, py, qx, qy, sign):
        dx, dy = px - qx, py - qy
        along = (dx * ux + dy * uy) * sign      # >0: beyond the true end
        perp = abs(-dx * uy + dy * ux)
        return perp + (0 if 0 <= along <= 0.16 else abs(along))
    e1 = max(end(w.x1, w.y1, t["x1"], t["y1"], -1), end(w.x2, w.y2, t["x2"], t["y2"], 1))
    e2 = max(end(w.x2, w.y2, t["x1"], t["y1"], -1), end(w.x1, w.y1, t["x2"], t["y2"], 1))
    return min(e1, e2)


def _end_err_exact(w, t):
    e1 = max(math.hypot(w.x1 - t["x1"], w.y1 - t["y1"]), math.hypot(w.x2 - t["x2"], w.y2 - t["y2"]))
    e2 = max(math.hypot(w.x1 - t["x2"], w.y1 - t["y2"]), math.hypot(w.x2 - t["x1"], w.y2 - t["y1"]))
    return min(e1, e2)
used, bad = set(), 0
for t in truth:
    cands = [(end_err(w, t), i) for i, w in enumerate(walls) if w.assembly == t["assembly"] and i not in used]
    d, i = min(cands) if cands else (9, None)
    if d < 0.02 and (t["thickness"] is None or (walls[i].thickness and abs(walls[i].thickness - t["thickness"]) < 0.005)):
        used.add(i)
    else:
        bad += 1
check("test office: every true wall found with correct thickness, nothing spurious",
      bad == 0 and len(walls) == len(truth), f"{len(truth)} true, {len(walls)} extracted, {bad} missed")

if fitz is None:
    print("SKIP  synthetic-PDF checks (PyMuPDF not installed)")
if fitz is not None:
  doc = fitz.open(); p = doc.new_page(width=200, height=200)
  p.draw_line((10, 50), (24, 50), color=(1, 0, 0), width=0.5)
  p.draw_line((10, 150), (150, 150), color=(1, 0, 0), width=0.5, stroke_opacity=0)
  fn = os.path.join(TMP, "short.pdf"); doc.save(fn)
  ws = extract_walls(fn, {"stroke=#ff0000 w=0.50": "metal"}, PT_TO_M * 100)
  check("stand-alone 0.49 m wall kept; invisible line ignored", len(ws) == 1 and ws[0].length < 0.6, f"{len(ws)} walls")

  for rot in (90, 180, 270):
      doc = fitz.open(); p = doc.new_page(width=200, height=100)
      p.draw_line((10, 20), (190, 20), color=(1, 0, 0), width=2); p.set_rotation(rot)
      fn = os.path.join(TMP, f"rot{rot}.pdf"); doc.save(fn)
      pix = fitz.open(fn)[0].get_pixmap()
      a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n)
      ys, xs = np.where((a[:, :, 0] > 200) & (a[:, :, 1] < 80))
      ws = extract_walls(fn, {"stroke=#ff0000 w=2.00": "metal"}, 1.0, pair=False)  # 1 m per pt: units = points
      w = ws[0]
      err = max(abs(min(w.x1, w.x2) - xs.min()), abs(max(w.x1, w.x2) - xs.max() - 1),
                abs(min(w.y1, w.y2) - ys.min()), abs(max(w.y1, w.y2) - ys.max() - 1))
      check(f"page rotated {rot} deg: walls line up with rendered page", err <= 1.5, f"max offset {err:.1f} pt")
      if pdf_walls.BACKEND == "pymupdf" and _has("pdfplumber"):
          wp = extract_walls(fn, {"stroke=#ff0000 w=2.00": "metal"}, 1.0, pair=False, backend="pdfplumber")[0]
          d = sorted([(round(wp.x1), round(wp.y1)), (round(wp.x2), round(wp.y2))]) == \
              sorted([(round(w.x1), round(w.y1)), (round(w.x2), round(w.y2))])
          check(f"page rotated {rot} deg: pdfplumber backend gives the same wall", d)

print("--- junction closing")
from pdf_walls import close_junctions
# L corner of two 300 mm walls, centrelines stopping 0.15 m short of the corner (as pairing leaves them)
Lc = close_junctions([Wall(0.15, 0, 10, 0, "cavity_external", 0.3), Wall(0, 0.15, 0, 10, "cavity_external", 0.3)])
check("L corner: both centrelines extended to meet at the corner",
      abs(Lc[0].x1) < 1e-6 and abs(Lc[1].y1) < 1e-6, f"{Lc[0].x1:.3f}, {Lc[1].y1:.3f}")
Tj = close_junctions([Wall(0, 0, 10, 0, "cavity_external", 0.3), Wall(5, 0.15, 5, 4, "plasterboard_stud", 0.1)])
check("T junction: partition extended to the external wall centreline", abs(Tj[1].y1) < 1e-6, f"{Tj[1].y1:.3f}")
Dg = close_junctions([Wall(0, 0, 10, 0, "cavity_external", 0.3), Wall(5, 0.9, 5, 4, "plasterboard_stud", 0.1),
                      Wall(0, 5, 4, 5, "plasterboard_stud", 0.1), Wall(4.9, 5, 10, 5, "plasterboard_stud", 0.1)])
check("door openings (0.9 m) and collinear gaps are not closed",
      abs(Dg[1].y1 - 0.9) < 1e-6 and abs(Dg[2].x2 - 4) < 1e-6 and abs(Dg[3].x1 - 4.9) < 1e-6)
wl, cnt = wall_loss_grid(Radio("R", 2, 2, 20, "1", z=1.0), Lc, point_grid([(-2, -2)]), 5.5)
check("ray through the closed L corner is attenuated (no slot)", float(wl[0, 0]) > 10, f"{float(wl[0, 0]):.1f} dB")

if fitz is not None:
    doc = fitz.open(); p = doc.new_page(width=200, height=200)
    q = [fitz.Point(20, 20), fitz.Point(120, 20), fitz.Point(120, 25), fitz.Point(20, 25), fitz.Point(20, 20)]
    p.draw_polyline(q, color=None, fill=(0.8, 0.8, 0.8), closePath=True)   # fill as its own path
    p.draw_polyline(q, color=(0, 0, 0), width=0.3, closePath=True)         # outline as another
    fn = os.path.join(TMP, "split.pdf"); doc.save(fn)
    keys = {s[0] for s in pdf_walls.raw_segments(fn, 0, "pymupdf")[0]}
    check("separate fill and outline paths of one wall give one style", keys == {"stroke=#000000 w=0.30 fill=#cccccc"}, str(keys))

print("--- configuration validation")
check("NR 15 MHz @ 30 kHz accepted (38 RB)", Radio("n", 0, 0, 20, "1", "nr", 15, 30).subcarriers() == 12 * 38)
for bad_args, label in [((20, "1", "nr", 100.9, 30), "NR 100.9 MHz rejected"),
                        ((20, "1", "5g", 20), "unknown technology rejected"),
                        ((20, "1", "wifi", 30), "Wi-Fi 30 MHz channel rejected")]:
    try:
        Radio("x", 0, 0, *bad_args); check(label, False)
    except ConfigError:
        check(label, True)
try:
    predict([], [], point_grid([(1, 1)]), 5.5); check("no radios rejected", False)
except ConfigError:
    check("no radios rejected", True)

print("--- serving cell, SINR, margin")
A = Radio("A", 0, 0, 30, "c", "nr", 100, 30, z=1.0)
B = Radio("B", 10, 0, 25, "c", "nr", 20, 30, z=1.0)
L = predict([A, B], [], point_grid([(5, 0)]), 3.9)["layers"]["nr"]
check("mixed bandwidths: serving cell chosen on RSRP (20 MHz cell wins)", int(L["best"][0, 0]) == 1)
C = Radio("C", 0, 0, 60, "x", z=1.0); D = Radio("D", 10, 0, 60, "x", z=1.0)
L = predict([C, D], [], point_grid([(5, 0)]), 5.5)["layers"]["wifi"]
near("two equal co-channel APs, midpoint: SINR = 0 dB", float(L["sinr"][0, 0]), 0.0, 0.01)
L2 = predict([C, D], [], point_grid([(5, 0)]), 5.5, margin=7.7)["layers"]["wifi"]
near("margin lowers wanted signal only: SINR drops by the margin", float(L2["sinr"][0, 0]), -7.7, 0.01)
E1 = Radio("E1", 0, 0, 60, "x", z=1.0, cell="S"); E2 = Radio("E2", 10, 0, 60, "x", z=1.0, cell="S")
L3 = predict([E1, E2], [], point_grid([(5, 0)]), 5.5)["layers"]["wifi"]
L4 = predict([E1], [], point_grid([(5, 0)]), 5.5)["layers"]["wifi"]
near("shared cell: two equal units add 3 dB and do not interfere", float(L3["best_dbm"][0, 0] - L4["best_dbm"][0, 0]), 3.01, 0.02)
check("shared cell: SINR equals SNR (no self-interference)", abs(float(L3["sinr"][0, 0] - L3["snr"][0, 0])) < 1e-9)
try:
    predict([E1, Radio("E3", 5, 5, 60, "y", z=1.0, cell="S")], [], point_grid([(5, 0)]), 5.5)
    check("shared cell with mismatched channels rejected", False)
except ConfigError:
    check("shared cell with mismatched channels rejected", True)
near("90% confidence margin for sigma 6 dB = 1.2816 x 6", margin_db(6.0), 7.689, 0.01)

print("--- occupied area")
Lshape = [(0, 0, 20, 0), (20, 0, 20, 10), (20, 10, 10, 10), (10, 10, 10, 20), (10, 20, 0, 20), (0, 20, 0, 0)]
lw = [Wall(*s, "cavity_external", 0.3) for s in Lshape] + [Wall(50, 50, 52, 50, "metal")]  # stray line far away
import planner as _pl
if _pl.HAVE_SHAPELY:
    area = occupied_area(lw, {})
    near("L-shaped building: area is the L (300 m2), not its bounding box (400 m2)", area.area, 300.0, 1.0)
else:
    print("SKIP  footprint tracing (shapely not installed)")
area = occupied_area(lw, {"area_polygon": [[0, 0], [20, 0], [20, 10], [10, 10], [10, 20], [0, 20]]})
near("explicit area_polygon: L area 300 m2", area.area, 300.0, 1.0)

print("--- PDF backends")
office = os.path.join(ROOT, "examples", "test_office.pdf")
wifi_cfg = json.load(open(os.path.join(ROOT, "examples", "project_wifi.json")))
if pdf_walls.fitz is not None and _has("pdfplumber"):
    def norm(w):
        p = sorted([(round(w.x1, 2), round(w.y1, 2)), (round(w.x2, 2), round(w.y2, 2))])
        return (w.assembly, *p, round(w.thickness or 0, 3))
    wa = sorted(map(norm, extract_walls(office, wifi_cfg["styles"], PT_TO_M * 100, backend="pymupdf")))
    wb = sorted(map(norm, extract_walls(office, wifi_cfg["styles"], PT_TO_M * 100, backend="pdfplumber")))
    check("test office: PyMuPDF and pdfplumber backends extract identical walls", wa == wb and len(wa) == 31,
          f"{len(wa)} vs {len(wb)}")
else:
    print("SKIP  backend parity (needs both PyMuPDF and pdfplumber)")

print("--- command line: run, search")
import contextlib, io
import planner
proj = dict(json.load(open(os.path.join(ROOT, "examples", "project_n77_single.json"))))
proj["pdf"] = office; proj["output"] = os.path.join(TMP, "out"); proj["grid_m"] = 0.5
pj = os.path.join(TMP, "p.json"); json.dump(proj, open(pj, "w"))
with contextlib.redirect_stdout(io.StringIO()):
    planner.cmd_run(pj)
summ = json.load(open(os.path.join(TMP, "out", "summary.json")))
check("run writes summary.json marked DRAFT with the 7.7 dB margin",
      summ["status"].startswith("DRAFT") and abs(summ["margin_db"] - 7.69) < 0.01 and "nr" in summ["layers"])
check("run writes walls.png and RSRP map", all(os.path.exists(os.path.join(TMP, "out", n)) for n in ("walls.png", "rsrp.png")))
with contextlib.redirect_stdout(io.StringIO()):
    rows = planner.cmd_search(pj, "gNB1", step=3.0, grid_m=1.0)
bx, by = rows[0][:2]
check("search: best single-cell position is near the floor centre found before (23, 18)",
      abs(bx - 23) <= 4 and abs(by - 18) <= 4, f"best ({bx:.1f}, {by:.1f})")

proj2 = dict(proj); proj2["extra_walls"] = [{"x1": 20, "y1": 12, "x2": 26, "y2": 12, "assembly": "metal"}]
proj2["remove_wall_regions"] = [[[32, 18], [34, 18], [34, 26], [32, 26]]]      # comms-room side wall (x = 33)
proj2["styles"] = dict(proj["styles"], **{"stroke=#123456 w=9.99": "metal"})
pj2 = os.path.join(TMP, "p2.json"); json.dump(proj2, open(pj2, "w"))
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    P2 = planner.load_project(pj2)
check("extra_walls added and remove_wall_regions applied",
      any(w.style == "extra_walls" for w in P2["walls"]) and not any(abs(w.x1 - 33) < 0.05 and abs(w.x2 - 33) < 0.05 for w in P2["walls"]))
check("mapped style missing from the drawing gives a MISSING warning", "MISSING" in buf.getvalue() and "#123456" in buf.getvalue())
tab = planner.wall_table(P2["walls"], 3.9)
check("wall table reports loss at drawn thickness (concrete 200 mm = 20.4 dB)", tab["concrete_200"]["loss_db_used"] == [20.4, 20.4])
two = dict(proj); two["radios"] = proj["radios"] + [dict(proj["radios"][0], name="gNB2", x=10, y=15)]
pj3 = os.path.join(TMP, "p3.json"); json.dump(two, open(pj3, "w"))
with contextlib.redirect_stdout(io.StringIO()):
    rows = planner.cmd_search(pj3, "gNB2", step=3.0, grid_m=1.0, objective="sinr", min_sep_m=4.0)
check("search keeps candidates at least min_sep from other radios",
      min(math.hypot(r[0] - 23, r[1] - 18) for r in rows) >= 4.0)

print("--- door scale check and room height")


def door(x, y, mm, scale, a0=0.0, leaf=True, n=8):
    """Door swing in PDF points: quarter arc about (x, y) plus the leaf line."""
    r = mm / scale / 25.4 * 72
    p = [(x + r * math.cos(a0 + math.pi / 2 * i / n), y + r * math.sin(a0 + math.pi / 2 * i / n)) for i in range(n + 1)]
    out = [("arc", *a, *b) for a, b in zip(p[:-1], p[1:])]
    return out + ([("leaf", x, y, *p[0])] if leaf else [])


sizes = [762, 762, 926, 926, 926, 1010, 1010]
plan75 = [s for i, mm in enumerate(sizes) for s in door(100 + 60 * i, 100, mm, 75, i * 0.7)]
chairs = [s for i in range(50) for s in door(100 + 15 * i, 300, 300, 75, leaf=False)]
wd = pdf_walls.door_widths(plan75 + chairs)
check("doors: every swing measured, curves without a leaf ignored",
      len(wd) == 7 and np.allclose(sorted(np.array(wd) * 25.4 / 72 * 75), sizes, atol=2), f"{len(wd)} found")
check("doors: the same swing drawn twice counts once", len(pdf_walls.door_widths(plan75 + plan75)) == 7)
good, wrong = planner.scale_check(wd, 75), planner.scale_check(wd, 50)
check("doors: true scale 1:75 accepted", good["ok"] is True and good["narrowest_mm"] == 762)
check("doors: wrong scale 1:50 rejected and 1:75 suggested", wrong["ok"] is False and wrong["plausible_scales"][0] == 75
      and "1:75" in planner.scale_message(wrong))
check("doors: 1:100 rejected too", planner.scale_check(wd, 100)["ok"] is False)
w926 = [926 / 100 / 25.4 * 72] * 5
check("doors: a floor with only 926 mm doors is not called wrong", planner.scale_check(w926, 100)["ok"] is True)
check("doors: fewer than 3 gives no verdict", planner.scale_check(wd[:2], 50)["ok"] is None)
if fitz is not None:
    doc = fitz.open(); p = doc.new_page(width=600, height=200)
    for i, mm in enumerate((762, 762, 926, 1010)):
        r = mm / 75 / 25.4 * 72; c = fitz.Point(60 + 120 * i, 60)
        k = 0.5523 * r
        p.draw_line(c, c + (r, 0))
        p.draw_bezier(c + (r, 0), c + (r, k), c + (k, r), c + (0, r))
    fn = os.path.join(TMP, "doors.pdf"); doc.save(fn)
    for be in ["pymupdf"] + (["pdfplumber"] if _has("pdfplumber") else []):
        v = planner.scale_check(pdf_walls.door_widths(pdf_walls.raw_segments(fn, 0, be)[0]), 75)
        check(f"doors: read from a real PDF ({be})", v["doors"] == 4 and v["ok"] is True and abs(v["narrowest_mm"] - 762) <= 4, str(v["narrowest_mm"]))
rd_ = {k: v for k, v in proj["radios"][0].items() if k != "z"}
check("room height: default 2.4 m puts a radio with no z at 2.3 m", planner.make_radios({"radios": [rd_]})[0].z == 2.3)
check("room height: ceiling_height_m and an explicit z are respected",
      planner.make_radios({"radios": [rd_], "ceiling_height_m": 8})[0].z == 7.9
      and planner.make_radios({"radios": [dict(rd_, z=3.0)]})[0].z == 3.0)
low = {k: v for k, v in proj.items() if k != "ceiling_height_m"}
pj4 = os.path.join(TMP, "p4.json"); json.dump(low, open(pj4, "w")); buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    planner.load_project(pj4)
check("room height: a 3 m radio under an assumed 2.4 m ceiling gives a warning", "above the 2.4 m ceiling" in buf.getvalue())

print("--- doors closed")
from pdf_walls import door_swings, find_doors
row = [Wall(0, 0, 4, 0, "plasterboard_stud"), Wall(4.9, 0, 9, 0, "plasterboard_stud"), Wall(9, 0, 9, -4, "plasterboard_stud")]
dd, ns, ng = find_doors(row, [], "office_door")
check("a 0.9 m gap in a wall becomes one door that fills it", (ns, ng) == (0, 1) and sorted((dd[0].x1, dd[0].x2)) == [4, 4.9])
check("a 1.6 m opening with no door swing stays open", find_doors([row[0], Wall(5.6, 0, 9, 0, "plasterboard_stud")], [], "office_door")[0] == [])
check("a corridor between a wall end and a side wall stays open", find_doors([row[0], Wall(5, -3, 5, 3, "plasterboard_stud")], [], "office_door")[0] == [])
check("aisles between racks are not doors", find_doors([Wall(0, 0, 4, 0, "racking", None, "", 5.5), Wall(4.9, 0, 9, 0, "racking", None, "", 5.5)], [], "office_door")[0] == [])
sw = [(r * 0.0254 / 72 * 100, c * 0.0254 / 72 * 100, [e * 0.0254 / 72 * 100 for e in s]) for r, c, s in door_swings(door(0, 0, 900, 100))]
near("a door swing shuts from the hinge to the far end of its arc", math.hypot(sw[0][2][0][0], sw[0][2][0][1] - 0.9), 0, 0.002)
cor = [Wall(-3, -0.05, -0.05, -0.05, "concrete_200"), Wall(0.95, -0.05, 4, -0.05, "concrete_200")]
D2, ns, ng = find_doors(cor, [(0.9, (0, 0), [(0.9, 0.0)])], "office_door")
check("swing and gap at the same doorway count once, and the frame leaves no slot", (ns, ng) == (1, 0) and abs(D2[0].x1 + 0.05) < 1e-6 and abs(D2[0].x2 - 0.95) < 1e-6)
check("a swing where the wall is already solid adds nothing", find_doors([Wall(-3, 0, 4, 0, "metal")], [(0.9, (0, 0), [(0.9, 0.0), (0.0, 0.9)])], "office_door")[0] == [])
check("a swing with no wall near it is ignored", find_doors(cor, [(0.9, (20, 20), [(20.9, 20)])], "office_door")[1] == 0)
tp = {"pdf": os.path.join(ROOT, "examples", "test_office.pdf"), "scale": 100, "frequency_ghz": 3.7, "styles": json.load(open(os.path.join(ROOT, "examples", "project_n77.json")))["styles"]}
def office(**kw):
    fn = os.path.join(TMP, "doors_office.json"); json.dump({**tp, **kw}, open(fn, "w")); return planner.load_project(fn, need_radios=False)
O0, O1 = office(doors="open"), office()
check("test office: all 5 doors close unless the project says open", O0["doors"]["closed"] == 0 and O1["doors"]["closed"] == 5 and len(O1["walls"]) == len(O0["walls"]) + 5)
O2 = office(doors="closed", door_material="metal", open_door_regions=[[[10, 8], [12, 8], [12, 10], [10, 10]]])
check("door material can be changed and one door left open", O2["doors"]["closed"] == 4 and O2["doors"]["left_open"] == 1 and O2["doors"]["material"] == "metal")
rr = lambda P: float(predict([Radio("R", 11, 12, 20, "1", z=1.0)], P["walls"], point_grid([(11, 7)]), 3.7)["rx"][0, 0, 0])
near("signal through a doorway drops by the door's loss", rr(O0) - rr(O1), float(LIBRARY["office_door"].loss_db(3.7, 0.0)), 0.05)
try:
    office(doors="shut"); check("bad doors setting refused", False)
except ConfigError as e:
    check("bad doors setting refused", "doors" in str(e))

print("--- device gain and signal bending round corners")
from engine import diffraction_loss_grid, knife_edge_db, wall_edges
gA, gB = Radio("A", 0, 0, 20, "1", z=1.0), Radio("B", 30, 0, 20, "1", z=1.0)
G0 = predict([gA, gB], [], point_grid([(10, 0)]), 5.5)["layers"]["wifi"]
G3 = predict([gA, gB], [], point_grid([(10, 0)]), 5.5, rx_gain_dbi=3.0)["layers"]["wifi"]
near("device gain of 3 dBi adds exactly 3 dB of signal", float(G3["best_dbm"][0, 0] - G0["best_dbm"][0, 0]), 3.0, 1e-9)
near("device gain raises interference too, so SINR hardly moves", float(G3["sinr"][0, 0] - G0["sinr"][0, 0]), 0.0, 0.01)
near("knife edge: 6 dB when the edge touches the path (P.526)", float(knife_edge_db(0.0)), 6.0, 0.05)
near("knife edge: v = 2.4 gives 20.5 dB (P.526)", float(knife_edge_db(2.4)), 20.5, 0.1)
screen = [Wall(5, 0, 5, 50, "metal")]                                # ends at (5, 0); the radio and device sit behind it
sR, sP = Radio("S", 0, 1, 20, "1", z=1.0), point_grid([(10, 1), (10, -8), (10, 40)])
off, on = predict([sR], screen, sP, 3.7)["rx"][0, 0], predict([sR], screen, sP, 3.7, diffraction=True)["rx"][0, 0]
exd = 2 * math.hypot(5, 1.02) - 10
want = 6.9 + 20 * math.log10(math.sqrt((2 * math.sqrt(exd / (0.299792458 / 3.7)) - 0.1) ** 2 + 1) + 2 * math.sqrt(exd / (0.299792458 / 3.7)) - 0.1)
near("bending round a metal screen matches a hand calculation", float(20 - fspl(10, 3.7) - on[0]), want, 0.1)
check("bending never lowers the signal, and leaves clear paths alone", bool(np.all(on >= off - 1e-9)) and abs(float(on[1] - off[1])) < 1e-9)
check("light walls give no edges; a wall drawn in two pieces has no edge at the join",
      wall_edges([Wall(0, 0, 4, 0, "plasterboard_stud")], 5.5) == [] and len(wall_edges([Wall(0, 0, 4, 0, "metal"), Wall(4, 0, 9, 0, "metal")], 5.5)) == 2)
box = wall_edges([Wall(0, 0, 0, 5, "metal"), Wall(0, 0, 5, 0, "metal")], 5.5)
check("a corner's edge sits outside both walls", any(abs(x + 0.02) < 1e-6 and abs(y + 0.02) < 1e-6 for x, y in box), str(box))
lowrack = [Wall(5, 0, 5, 50, "racking", None, "", 1.2)]
D1 = diffraction_loss_grid(sR, lowrack, sP, 3.7, np.full((1, 3), 99.0))
check("part-height walls count as full height on the bent path", D1[0, 2] > 6)
for bad in ({"rx_gain_dbi": "3"}, {"rx_gain_dbi": 99}, {"diffraction": "yes"}, {"rx_height_m": -1}):
    try:
        planner.validate_config({"pdf": "x", "scale": 100, "frequency_ghz": 5.5, "styles": {}, **bad}, False); check(f"bad device setting refused: {bad}", False)
    except ConfigError as e:
        check(f"bad device setting refused: {bad}", list(bad)[0] in str(e))

print("--- part-height racking")
rack = [Wall(5, -50, 5, 50, "racking", None, "", 5.5)]
hi = Radio("H", 0, 0, 20, "1", z=6.4)                       # ray falls 5.4 m from 6.4 to 1.0
lossy = lambda x, walls=rack, r=hi: float(wall_loss_grid(r, walls, point_grid([(x, 0)]), 2.14)[0][0, 0])
# height over the rack at x = 5 is 6.4 - 5.4 * 5 / d: 5.5 m at d = 30 m
near("racking: ray to 29 m crosses below the top and is attenuated", lossy(29.0), 10.0, 1e-6)
near("racking: ray to 31 m clears the top, no loss", lossy(31.0), 0.0, 1e-6)
near("racking: same rack floor to ceiling always blocks", lossy(31.0, [Wall(5, -50, 5, 50, "racking")]), 10.0, 1e-6)
near("racking: low antenna is always blocked", lossy(31.0, rack, Radio("L", 0, 0, 20, "1", z=2.3)), 10.0, 1e-6)
P5 = predict([hi], rack, point_grid([(31.0, 0)]), 2.14, rx_height_m=0.2)     # 5.4 m over the rack: now blocked
P6 = predict([hi], rack, point_grid([(31.0, 0)]), 2.14, rx_height_m=1.0)
check("racking: receiver height is used in the clearance test", float(P6["rx"][0, 0, 0] - P5["rx"][0, 0, 0]) > 9.9)

mr = planner.edit_walls([Wall(0, 0, 2, 0, "glass_partition"), Wall(0, 9, 2, 9, "glass_partition"), Wall(0, 0, 0, 1, "metal")],
                        {"material_regions": [{"polygon": [[-1, -1], [3, -1], [3, 3], [-1, 3]], "from": "glass_partition", "assembly": "glazing_irr"}]})
check("material_regions: only matching walls inside the region change", [w.assembly for w in mr] == ["glazing_irr", "glass_partition", "metal"])

print("--- mounting areas")
sq = lambda x1, y1, x2, y2: [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]
mnt = {"status": "assumed", "zones": [{"name": "Open plan", "polygon": sq(6, 6, 16, 22), "z": 2.6}, {"name": "Slot", "polygon": sq(28.2, 14.2, 28.8, 14.8)}],
       "no_go": [{"name": "Director", "polygon": sq(6, 6, 12, 14)}]}
mcfg = {"mounting": mnt, "ceiling_height_m": 3.1}
check("mounting: allowed, no-go and outside are told apart; no-go wins where they overlap",
      [planner.mount_spot(mcfg, *q)[0] for q in ((14, 18), (8, 8), (30, 20))] == [True, False, False])
check("mounting: no zones means anywhere outside the no-go areas",
      [planner.mount_spot({"mounting": {"status": "assumed", "no_go": mnt["no_go"]}}, *q)[0] for q in ((30, 20), (8, 8))] == [True, False]
      and planner.mount_spot({}, 8, 8)[0])
zr = lambda x, y, **k: planner.make_radios(dict(mcfg, radios=[dict(rd_, x=x, y=y, **k)]))[0].z
check("mounting: zone height is the default z; an explicit z is kept; elsewhere the ceiling rule applies", (zr(14, 18), zr(14, 18, z=2.0), zr(30, 20)) == (2.6, 2.0, 3.0))
bad = lambda **k: len(planner.mounting_errors({"mounting": dict(mnt, **k)}))
check("mounting: 'confirmed' needs a name, and bad status, shape or height are refused",
      (bad(), bad(status="confirmed"), bad(status="confirmed", confirmed_by="Client, 19 Dec"), bad(status="yes"), bad(zones=[{"name": "A", "polygon": [[0, 0], [1, 1]]}]), bad(zones=[{"name": "A", "polygon": sq(0, 0, 1, 1), "z": "high"}]))
      == (0, 1, 0, 1, 1, 1))
m1 = dict(proj, mounting=mnt, radios=[dict(rd_, name="A", x=8, y=8), dict(rd_, name="B", x=30, y=20), dict(rd_, name="C", x=14, y=18), dict(rd_, name="D", x=14, y=20, z=1.5)])
pm = planner.mounting_report(m1)["problems"]
check("mounting: run report names radios in no-go areas, outside zones and at the wrong height", len(pm) == 3 and "Director" in pm[0] and "outside" in pm[1] and pm[2].startswith("D"), str(pm))
m2 = dict(proj, mounting=mnt, radios=[rd_]); pm2 = os.path.join(TMP, "m2.json"); json.dump(m2, open(pm2, "w")); buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    mrows = planner.cmd_search(pm2, rd_["name"], step=2.0, grid_m=1.0); planner.cmd_run(pm2)
check("mounting: search only tries allowed places", len(mrows) > 5 and all(planner.mount_spot(m2, r[0], r[1])[0] for r in mrows))
check("mounting: search uses each zone's agreed height, else the radio's own", {r[6] for r in mrows if r[0] < 20} == {2.6} and {r[6] for r in mrows if r[0] > 20} == {planner.make_radios(m2)[0].z})
check("mounting: a zone smaller than the search step still gets one position", sum(r[0] > 20 for r in mrows) == 1)
sm = json.load(open(os.path.join(TMP, "out", "summary.json")))["mounting"]
check("mounting: summary.json records the status and the problem", sm["status"] == "assumed" and len(sm["problems"]) == 1 and "assumed, not confirmed" in buf.getvalue() and "WARNING: MOUNTING" in buf.getvalue())
with contextlib.redirect_stdout(buf):
    planner.cmd_run(pj)
check("mounting: a project without it is warned about and marked 'not agreed'",
      json.load(open(os.path.join(TMP, "out", "summary.json")))["mounting"]["status"] == "not agreed" and "have not been agreed" in buf.getvalue())
m3 = {k: m2[k] for k in ("pdf", "mounting", "name", "output")}; m3["scale"] = proj.get("scale", 100); pm3 = os.path.join(TMP, "m3.json"); json.dump(m3, open(pm3, "w"))
with contextlib.redirect_stdout(io.StringIO()):
    planner.cmd_mounting(pm3)
check("mounting: the marked-up plan needs only the PDF, scale and areas", os.path.exists(os.path.join(TMP, "out", "mounting.png")))
try:
    with contextlib.redirect_stdout(io.StringIO()):
        json.dump(dict(m2, mounting=dict(mnt, zones=[{"name": "Off the plan", "polygon": sq(900, 900, 901, 901)}])), open(pm2, "w")); planner.cmd_search(pm2, rd_["name"], step=2.0, grid_m=1.0)
    stopped = False
except planner.ConfigError:
    stopped = True
check("mounting: search stops rather than using a place that isn't allowed", stopped)

print("--- calibration")
from engine import Radio as _R
rng = np.random.default_rng(1)
P = planner.load_project(pj)
pts = [(x, y) for x in np.arange(6, 38, 2.5) for y in (6, 13, 18, 23)]
g = point_grid(pts)
truth_v = planner.run_predict(P, planner.make_radios(P["cfg"]), g, 0.0)["layers"]["nr"]["rsrp"][0]
meas = truth_v - 2.0 + rng.normal(0, 3.0, len(pts))          # model reads 2 dB high, 3 dB scatter
sv = os.path.join(TMP, "survey.csv")
with open(sv, "w") as fh:
    fh.write("point,x,y,measured_dbm\n")
    for i, ((x, y), m) in enumerate(zip(pts, meas)):
        fh.write(f"P{i},{x},{y},{m:.2f}\n")
with contextlib.redirect_stdout(io.StringIO()):
    sug, warns = planner.cmd_calibrate(pj, sv)
check("calibrate recovers a known -2 dB bias and 3 dB scatter",
      abs(sug["bias_db"] + 2) < 1.0 and abs(sug["sigma_db"] - 3) < 0.8 and sug["points"] == len(pts),
      f"bias {sug['bias_db']}, sigma {sug['sigma_db']}, n {sug['points']}")
m_cal, lab, dr = planner.margin_policy({"calibration": {"sigma_db": 3.0, "bias_db": -2.0}})
near("calibrated margin = 1.28 x sigma + model-high bias", m_cal, 1.2816 * 3 + 2, 0.01)
m_cal2, _, _ = planner.margin_policy({"calibration": {"sigma_db": 3.0, "bias_db": +4.0}})
check("model-low bias is not credited (margin not reduced)", abs(m_cal2 - 1.2816 * 3) < 0.01 and not dr)

print(f"\n{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
