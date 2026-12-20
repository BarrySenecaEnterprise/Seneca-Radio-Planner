# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Seneca Enterprise Ltd. Part of Seneca Radio Planner; see LICENSE.
"""Checks of the outdoor planner against hand calculations, independent code and
known-bad inputs.  Run: python tests/test_outdoor.py"""
import json, math, os, shutil, sys, tempfile, xml.etree.ElementTree as ET
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from models import antenna_gain, foliage_loss, knife_edge_loss, o2i_loss, path_loss_38901
from terrain import Grid, analyse_paths
from engine import Z90, ConfigError, Sector, Settings, predict, NR_RB

results = []
TMP = tempfile.mkdtemp()


def check(name, ok, detail=""):
    results.append(bool(ok)); print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""))


def near(name, got, want, tol):
    check(name, abs(got - want) <= tol, f"got {got:.3f}, expected {want:.3f} +/-{tol}")


def flat(n=200, res=1.0, z=0.0):
    a = np.full((n, n), z); return Grid(a.copy(), a.copy(), np.zeros((n, n), bool), 0.0, n * res, res, "EPSG:27700")


def px(g, x, y):
    r, c = g.rc(x, y); return int(round(float(r))), int(round(float(c)))


print("--- 38.901 path loss (hand calculations)")
d2, hb, hu, f = 300.0, 25.0, 1.5, 3.9
d3 = math.hypot(d2, hb - hu)
pl, sg = path_loss_38901("UMa", d2, hb, hu, f, True)
near("UMa LOS 300 m, 3.9 GHz = 28 + 22log d3D + 20log fc", float(pl), 28 + 22 * math.log10(d3) + 20 * math.log10(f), 1e-6)
near("UMa LOS sigma 4 dB", float(sg), 4.0, 0)
pln, sgn = path_loss_38901("UMa", d2, hb, hu, f, False)
near("UMa NLOS 300 m = max(LOS, 13.54 + 39.08log d3D + 20log fc)", float(pln),
     max(float(pl), 13.54 + 39.08 * math.log10(d3) + 20 * math.log10(f)), 1e-6)
for sc, h in (("UMa", 25), ("UMi", 10), ("RMa", 35), ("SMa", 35)):
    if sc in ("RMa", "SMa"):
        dbp = 2 * math.pi * h * hu * f * 1e9 / 299792458
    else:
        dbp = 4 * (h - 1) * (hu - 1) * f * 1e9 / 299792458
    a, _ = path_loss_38901(sc, dbp * 0.9999, h, hu, f, True); b, _ = path_loss_38901(sc, dbp * 1.0001, h, hu, f, True)
    near(f"{sc} LOS continuous at the breakpoint ({dbp:.0f} m)", float(b - a), 0.0, 0.05)
d = np.linspace(10, 5000, 500)
for sc, h in (("UMa", 25), ("UMi", 10), ("RMa", 35), ("SMa", 35)):
    a, _ = path_loss_38901(sc, d, h, hu, f, True); b, _ = path_loss_38901(sc, d, h, hu, f, False)
    check(f"{sc}: NLOS >= LOS and both increase with distance", np.all(b >= a - 1e-9) and np.all(np.diff(a) > 0) and np.all(np.diff(b) > 0))
near("O2I low-loss at 3.5 GHz, 5 m inside = 12.7 + 2.5 dB", o2i_loss(3.5, "low", 5)[0], 15.2, 0.1)
near("O2I high-loss at 3.5 GHz, 5 m inside = 26.85 + 2.5 dB", o2i_loss(3.5, "high", 5)[0], 29.35, 0.1)
near("Weissberger 10 m foliage at 3.9 GHz = 0.45 f^0.284 d", float(foliage_loss(3.9, 10)), 0.45 * 3.9 ** 0.284 * 10, 1e-6)
near("Weissberger 50 m foliage at 3.9 GHz = 1.33 f^0.284 d^0.588", float(foliage_loss(3.9, 50)), 1.33 * 3.9 ** 0.284 * 50 ** 0.588, 1e-6)
near("knife edge J(0) = 6.0 dB (grazing)", float(knife_edge_loss(0.0)), 6.03, 0.02)
near("knife edge J(1) = 13.9 dB (P.526 Fig. 7)", float(knife_edge_loss(1.0)), 13.95, 0.05)
check("knife edge J = 0 below nu = -0.78", float(knife_edge_loss(-0.8)) == 0.0)

print("--- antenna pattern (38.901 Table 7.3-1)")
near("boresight = peak gain", float(antenna_gain(0, 0, 17, 65, 7, 0)), 17.0, 1e-9)
near("half beamwidth off in azimuth = -3 dB", float(antenna_gain(32.5, 0, 17, 65, 7, 0)), 14.0, 1e-9)
near("behind = gain - front-to-back (30 dB)", float(antenna_gain(180, 0, 17, 65, 7, 0)), -13.0, 1e-9)
near("4 deg downtilt: peak at 4 deg below horizon", float(antenna_gain(0, -4, 17, 65, 7, 4)), 17.0, 1e-9)
near("4 deg downtilt: horizon is 3.9 dB down (7 deg beam)", float(antenna_gain(0, 0, 17, 65, 7, 4)), 17 - 12 * (4 / 7) ** 2, 1e-9)
near("azimuth wraps: 350 deg = -10 deg", float(antenna_gain(350, 0, 17, 65, 7, 0)), float(antenna_gain(-10, 0, 17, 65, 7, 0)), 1e-9)

print("--- line of sight from rasters")
g = flat(); g.dsm[:, 100:102] = 10.0; g.buildings[:, 100:102] = True          # 10 m wall at x = 100-102
g = Grid(g.dtm, g.dsm, g.buildings, 0.0, 200.0, 1.0, "EPSG:27700")
p = analyse_paths(g, 50, 100, 5.0, 1.5, fc_ghz=3.9)
check("in front of a 10 m wall: clear", not p["blocked_building"][px(g, 80, 100)])
check("behind the wall: blocked by building", p["blocked_building"][px(g, 150, 100)])
check("behind the wall: one obstacle", p["n_obstacles"][px(g, 150, 100)] == 1)
p2 = analyse_paths(g, 50, 100, 40.0, 1.5, fc_ghz=3.9)
check("40 m antenna sees over the wall to 50 m beyond it", not p2["blocked_building"][px(g, 160, 100)])
gt = flat(); gt.dsm[:, 100:110] = 12.0                                       # 10 m deep tree belt (no footprint)
gt = Grid(gt.dtm, gt.dsm, gt.buildings, 0.0, 200.0, 1.0, "EPSG:27700", True)
pt = analyse_paths(gt, 50, 100, 5.0, 1.5, fc_ghz=3.9)
r_, c_ = px(gt, 150, 100)
check("behind a 10 m tree belt: not building-blocked", not pt["blocked_building"][r_, c_])
near("behind a 10 m tree belt: foliage depth about 10 m", float(pt["veg_depth_m"][r_, c_]), 10.0, 2.0)
gnf = Grid(gt.dtm, gt.dsm, gt.buildings, 0.0, 200.0, 1.0, "EPSG:27700", False)
check("without footprints the same trees count as a building (pessimistic)",
      analyse_paths(gnf, 50, 100, 5.0, 1.5, fc_ghz=3.9)["blocked_building"][r_, c_])
gh = flat(); X, Y = gh.centres(); gh.dtm = 20 * np.exp(-((X - 100) ** 2 + (Y - 100) ** 2) / (2 * 8 ** 2)); gh.dsm = gh.dtm.copy()
ph = analyse_paths(gh, 50, 100, 5.0, 1.5, fc_ghz=3.9)
check("behind a 20 m hill: blocked by terrain", ph["blocked_terrain"][px(gh, 150, 100)])
gi = flat(); gi.dsm[90:110, 140:170] = 12.0; gi.buildings[90:110, 140:170] = True   # building y 90-110, x 140-170
gi = Grid(gi.dtm, gi.dsm, gi.buildings, 0.0, 200.0, 1.0, "EPSG:27700")
pi = analyse_paths(gi, 50, 100, 5.0, 1.5, fc_ghz=3.9)
check("indoor receiver: its own walls are not counted (O2I covers them)", not pi["blocked_building"][px(gi, 160, 100)]
      and pi["indoor"][px(gi, 160, 100)])
gi2 = Grid(gi.dtm, gi.dsm.copy(), gi.buildings.copy(), 0.0, 200.0, 1.0, "EPSG:27700")
gi2.dsm[:, 100:102] = 10; gi2.buildings[:, 100:102] = True
check("indoor receiver behind another building: blocked",
      analyse_paths(gi2, 50, 100, 5.0, 1.5, fc_ghz=3.9)["blocked_building"][px(gi2, 160, 100)])
ge = Grid(np.zeros((10, 700)), np.zeros((10, 700)), np.zeros((10, 700), bool), 0.0, 200.0, 20.0, "EPSG:27700")
pe = analyse_paths(ge, 10, 100, 2.0, 1.5, fc_ghz=3.9)
check("flat earth 2 km, 2 m mast: clear", not pe["blocked_terrain"][px(ge, 2010, 100)])
check("flat earth 12 km, 2 m mast: blocked by the earth's bulge (4/3 earth)", pe["blocked_terrain"][px(ge, 12010, 100)])

print("--- diffraction over hills and wide buildings")
gs = flat(300, 2.0); X, Y = gs.centres()
hill = 30 * np.exp(-((X - 300) ** 2 + (Y - 300) ** 2) / (2 * 60 ** 2))
for label, noise in (("smooth hill", 0.0), ("hill with 10 cm LIDAR noise", 0.10)):
    z = hill + np.random.default_rng(5).normal(0, noise, hill.shape) if noise else hill
    ghl = Grid(z.copy(), z.copy(), np.zeros(z.shape, bool), 0.0, 600.0, 2.0, "EPSG:27700")
    q = analyse_paths(ghl, 60, 300, 20.0, 1.5, fc_ghz=3.9)
    m = q["blocked_terrain"]
    multi = 100 * np.mean(q["n_obstacles"][m] > 1)
    check(f"{label}: one hill counts as one obstacle", m.sum() > 1000 and multi <= (0 if not noise else 1),
          f"{m.sum()} shadowed px, {multi:.2f}% counted as several")


def hand_j(h, d1, d2):                               # scalar P.526 eq. 26 + 31, written out separately
    v = h * math.sqrt(2 / 0.0768698 * (1 / d1 + 1 / d2))
    return 0.0 if v <= -0.78 else 6.9 + 20 * math.log10(math.sqrt((v - 0.1) ** 2 + 1) + v - 0.1)


def block(width):                                    # 12 m high building starting at x = 100
    a = np.zeros((200, 200)); b = a.copy(); m = np.zeros(a.shape, bool)
    b[:, 100:100 + width] = 12.0; m[:, 100:100 + width] = True
    return Grid(a, b, m, 0.0, 200.0, 1.0, "EPSG:27700")


# antenna 5 m up at (50.5, 100.5); receiver at (170.5, 100.5); roof edges at x = 100.5 and 139.5
gw = block(40); qw = analyse_paths(gw, 50.5, 100.5, 5.0, 1.5, fc_ghz=3.9); rc = px(gw, 170.5, 100.5)
sag = lambda a, b: a * b / (2 * 4 / 3 * 6371e3)
direct = lambda d: 5 + (1.5 - 5) * d / 120 - sag(d, 120 - d)
v_far = (12 - direct(89)) * math.sqrt(1 / 89 + 1 / 31); v_near = (12 - direct(50)) * math.sqrt(1 / 50 + 1 / 70)
check("wide building: far roof edge is the worst edge", v_far > v_near)
main = hand_j(12 - direct(89), 89, 31)
near_side = hand_j(12 - (5 + 7 * 50 / 89 - sag(50, 39)), 50, 39)
far_side = hand_j(0 - (12 - 10.5 * 30 / 31 - sag(30, 1)), 30, 1)
want = main + (1 - math.exp(-main / 6)) * (near_side + far_side)
near("40 m wide building: loss = far edge + near edge (hand calculation)", float(qw["diff_loss_db"][rc]), want, 0.05)
gt1 = block(2); q1 = analyse_paths(gt1, 50.5, 100.5, 5.0, 1.5, fc_ghz=3.9)
near("2 m thin wall: single-edge loss only", float(q1["diff_loss_db"][rc]), float(knife_edge_loss(q1["nu_max"][rc])), 0.05)
check("wide building loses at least 5 dB more than its worst edge alone",
      float(qw["diff_loss_db"][rc]) > float(knife_edge_loss(qw["nu_max"][rc])) + 5,
      f"{float(qw['diff_loss_db'][rc]):.1f} vs {float(knife_edge_loss(qw['nu_max'][rc])):.1f} dB")

from engine import sector_loss
from models import pl_los_nlos
sh = Sector("H", "S", 60.0, 300.0, 20.0, 30.0, hpbw_h_deg=None, hpbw_v_deg=65)
zh = Grid(hill.copy(), hill.copy(), np.zeros(hill.shape, bool), 0.0, 600.0, 2.0, "EPSG:27700")
qh = analyse_paths(zh, 60, 300, 20.0, 1.5, fc_ghz=3.9)
c_h, _, _ = sector_loss(zh, sh, Settings(fc_ghz=3.9), qh)
rh = px(zh, 401, 301)
a_, _, n_, _ = pl_los_nlos("UMa", qh["d2d"], 20.0, 1.5, 3.9)
gain = antenna_gain(0, math.degrees(math.atan2(qh["z_rx"][rh] - qh["z_tx"], qh["d2d"][rh])), 0, None, 65)
near("deep hill shadow: full diffraction loss, not limited to the street NLOS figure", float(c_h[rh] + gain),
     float(a_[rh] + qh["diff_loss_db"][rh]), 1e-6)
check("  and that exceeds the NLOS figure here", a_[rh] + qh["diff_loss_db"][rh] > n_[rh] + 3)

ga = flat(150, 2.0, z=50.0)
bad = 0
for sx_, sy_ in ((101.3, 87.7), (33.0, 251.9), (290.0, 150.0)):
    qa = analyse_paths(ga, sx_, sy_, 25.0, 1.5, fc_ghz=3.9)
    bad += int((qa["blocked_terrain"] | (qa["nu_max"] > -0.78)).sum())          # blocked, or any diffraction loss
check("open flat ground is clear right up to the map's outermost pixels", bad == 0, f"{bad} bad px")

print("--- several houses, and trees with houses")


def scene(houses=(), trees=(), n=600):              # houses and tree belts (x from, x to, height) across the path
    a = np.zeros((60, n)); b = a.copy(); m = np.zeros(a.shape, bool)
    for x1, x2, h in trees: b[:, x1:x2] = h
    for x1, x2, h in houses: b[:, x1:x2] = h; m[:, x1:x2] = True
    return Grid(a, b, m, 0.0, 60.0, 1.0, "EPSG:27700")


def look(gr, x):                                    # loss and path details at x, antenna 20 m up at x = 10.5
    q = analyse_paths(gr, 10.5, 30.5, 20.0, 1.5, fc_ghz=2.14); r = px(gr, x, 30.5)
    sc = Sector("H", "S", 10.5, 30.5, 20.0, 30.0, hpbw_h_deg=None, hpbw_v_deg=65)
    cl, _, _ = sector_loss(gr, sc, Settings(fc_ghz=2.14), q)
    l_, _, n_, _ = pl_los_nlos("UMa", q["d2d"], 20.0, 1.5, 2.14)
    gn = antenna_gain(0, np.degrees(np.arctan2(q["z_rx"] - q["z_tx"], q["d2d"])), 0, None, 65)
    return dict(pl=float((cl + gn)[r]), los=float(l_[r]), nlos=float(n_[r]), j=float(q["diff_loss_db"][r]),
                veg=float(q["veg_depth_m"][r]), n=int(q["n_obstacles"][r]), blocked=bool(q["blocked_building"][r]))


def hand2(h, d1, d2):                               # as hand_j, at 2.14 GHz
    v = h * math.sqrt(2 / (0.299792458 / 2.14) * (1 / d1 + 1 / d2))
    return 0.0 if v <= -0.78 else 6.9 + 20 * math.log10(math.sqrt((v - 0.1) ** 2 + 1) + v - 0.1)


H2 = [(100, 101, 16.2), (300, 301, 8.0)]            # two thin houses, both above the line to x = 330.5 and 400.5
near_, far_ = look(scene(H2), 330.5), look(scene(H2), 400.5)
check("both houses cut the path", near_["n"] == 2 and far_["n"] == 2, f"{near_['n']}, {far_['n']}")
check("behind two houses the signal recovers over open ground",
      far_["pl"] - far_["los"] < near_["pl"] - near_["los"] - 2,
      f"{near_['pl'] - near_['los']:.1f} dB lost at 30 m behind, {far_['pl'] - far_['los']:.1f} dB at 100 m")
D = 390.0; ray = lambda d: 20 - 18.5 * d / D - sag(d, D - d)
e1, e2 = 16.2 - ray(90), 8.0 - ray(290)
check("  the second house is the worst edge here", e2 * math.sqrt(1 / 290 + 1 / 100) > e1 * math.sqrt(1 / 90 + 1 / 300))
m_ = hand2(e2, 290, 100); first = hand2(16.2 - (20 - 12.0 * 90 / 290 - sag(90, 200)), 90, 200)
behind = max(hand2(0 - (8.0 - 6.5 * d / 100 - sag(d, 100 - d)), d, 100 - d) for d in range(5, 100))   # bare ground behind it
near("two houses: worst edge plus the other house (hand calculation)", far_["j"], m_ + (1 - math.exp(-m_ / 6)) * (first + behind), 0.05)
ONE, belt = [(300, 301, 8.0)], [(380, 390, 9.0)]    # one house, 10 m of trees in the open ground behind it
tr_h, no_tr = look(scene(ONE, belt), 400.5), look(scene(ONE), 400.5)
near("one house then 10 m of trees: all the leaves on the path are counted", tr_h["veg"], 10.0, 1.01)
near("  and their loss is added to the house's", tr_h["pl"] - no_tr["pl"], float(foliage_loss(2.14, tr_h["veg"])), 0.01)
low = look(scene([(300, 301, 12.0)], [(270, 290, 8.0)]), 330.5)
straight = 20 - 18.5 * (285 - 10.5) / 320
check("trees the signal passes over on its way over a roof are not counted", low["blocked"] and low["veg"] == 0 and straight < 8.0,
      f"the straight line is {straight:.1f} m up at the 8 m trees")
bad_h, worst, cases = 0, 9.0, 0
for grove in ([(385, 395, 10.0)], [(320, 395, 14.0)]):      # 10 m of trees, and a deep wood, with the device just behind
    wo = look(scene([], grove), 400.5)
    for xh in range(150, 320, 25):
        for hh in (4.0, 6.0, 8.0, 10.0):
            wt = look(scene([(xh, xh + 8, hh)], grove), 400.5)
            cases += 1; worst = min(worst, wt["pl"] - wo["pl"]); bad_h += wt["pl"] < wo["pl"] - 1e-6
check("adding a house never makes the signal behind trees stronger", bad_h == 0, f"{bad_h} of {cases} cases, smallest change {worst:.2f} dB")
check("behind houses and trees the loss never exceeds 38.901 NLOS",
      all(v["pl"] <= v["nlos"] + 1e-6 for v in (look(scene(H2, belt), x) for x in (305.5, 330.5, 400.5, 500.5))))
hs = hill.copy(); hs[:, 205:210] += 8.0             # a 10 m belt of 8 m trees on the far side of the hill
hb_ = np.zeros(hill.shape, bool)
qa_, qb_ = (analyse_paths(Grid(hill.copy(), z_.copy(), hb_, 0.0, 600.0, 2.0, "EPSG:27700"), 60, 300, 20.0, 1.5, fc_ghz=3.9) for z_ in (hill, hs))
rt = px(zh, 425, 301); ca, cb = (sector_loss(zh, sh, Settings(fc_ghz=3.9), q_)[0][rt] for q_ in (qa_, qb_))
check("trees behind a hill add loss too", qb_["blocked_terrain"][rt] and qb_["veg_depth_m"][rt] > 0 and cb > ca + 1, f"{cb - ca:.1f} dB for {qb_['veg_depth_m'][rt]:.0f} m")

print("--- engine (hand calculations)")
st = Settings(fc_ghz=3.9)
gf = flat(400, 2.0)
s1 = Sector("A", "S", 400.0, 400.0, 25.0, 30.0, hpbw_h_deg=None, hpbw_v_deg=65, gain_dbi=0)
res = predict(gf, [s1], st)
x, y = 700.0, 400.0
r_, c_ = px(gf, x, y)
X, Y = gf.centres(); xd, yd = X[r_, c_], Y[r_, c_]
dd = math.hypot(xd - 400, yd - 400); d3 = math.hypot(dd, 23.5)
pl_h = 28 + 22 * math.log10(d3) + 20 * math.log10(3.9)
g_h = -min(12 * (math.degrees(math.atan2(-23.5, dd)) / 65) ** 2, 30)
m_h = Z90 * 6.0
want = 30 + g_h - pl_h - m_h - 10 * math.log10(12 * 273)
near("RSRP at 300 m on open flat ground = P + G - PL(UMa LOS) - margin - 10log(12 x 273)", float(res["rsrp"][r_, c_]), want, 0.05)
near("uncalibrated margin on a LOS path = 1.2816 x max(4, 6) dB", float(res["margin"][r_, c_]), 7.689, 0.01)
n_ul = -174 + 10 * math.log10(10 * 12 * 30e3) + 5
near("UL SNR = 23 dBm UE - coupling - margin - noise(10 PRB, NF 5)", float(res["ul_snr"][r_, c_]),
     23 - (pl_h - g_h) - m_h - n_ul, 0.05)
s2 = Sector("B", "T", 600.0, 400.0, 25.0, 30.0, hpbw_h_deg=None, hpbw_v_deg=65)
s1b = Sector("A", "S", 200.0, 400.0, 25.0, 30.0, hpbw_h_deg=None, hpbw_v_deg=65)
r2 = predict(gf, [s1b, s2], st)
r_, c_ = px(gf, 401, 300)
near("two equal co-channel cells, midpoint: SINR = -margin (interference not margined)", float(r2["sinr"][r_, c_]), -7.69, 0.15)
r3 = predict(gf, [Sector("A", "S", 200.0, 400.0, 25.0, 30.0, hpbw_h_deg=None, hpbw_v_deg=65, cell="X"),
                  Sector("B", "T", 600.0, 400.0, 25.0, 30.0, hpbw_h_deg=None, hpbw_v_deg=65, cell="X")], st)
near("same two as one shared cell: SINR = SNR - 3 dB allowance (no interference between them)", float(r3["sinr"][r_, c_] - r3["snr"][r_, c_]), -3.0, 1e-6)
r4 = predict(gf, [s1b, Sector("B", "T", 600.0, 400.0, 25.0, 30.0, hpbw_h_deg=None, hpbw_v_deg=65, channel="2")], st)
check("different channels do not interfere (SINR = SNR - 3 dB allowance)", abs(float(r4["sinr"][r_, c_] - r4["snr"][r_, c_]) + 3.0) < 1e-6)
stc = Settings(fc_ghz=3.9, calibration={"sigma_db": 5.0, "bias_db": -2.0})
near("calibrated margin = 1.2816 x sigma + model-high bias", float(predict(gf, [s1], stc)["margin"][0, 0]), Z90 * 5 + 2, 1e-6)
for bad, label in ((dict(bandwidth_mhz=100.9), "invalid NR bandwidth rejected"), (dict(scenario="Hata"), "unknown scenario rejected"),
                   (dict(height_m=500), "silly antenna height rejected"), (dict(tech="5g"), "unknown technology rejected")):
    try:
        Sector("Z", "S", 0, 0, **{"height_m": 25, "tx_power_dbm": 30, **bad}); check(label, False)
    except ConfigError:
        check(label, True)

print("--- suburban low-rise setting (SMa)")
import json, planner
d3 = math.hypot(525, 20 - 1.5); h = 5.8
near("SMa NLOS, 20 m mast, 5.8 m roofs, 525 m, 2.14 GHz (ITU-R M.2135 by hand)",
     float(path_loss_38901("SMa", 525.0, 20, 1.5, 2.14, False, h_bldg=h)[0]),
     161.04 - 7.1 * math.log10(20) + 7.5 * math.log10(h) - (24.37 - 3.7 * (h / 20) ** 2) * math.log10(20)
     + (43.42 - 3.1 * math.log10(20)) * (math.log10(d3) - 3) + 20 * math.log10(2.14)
     - (3.2 * math.log10(11.75 * 1.5) ** 2 - 4.97), 1e-6)
near("SMa NLOS sigma 8 dB", float(path_loss_38901("SMa", 525.0, 20, 1.5, 2.14, False)[1]), 8.0, 0)
check("higher roofs lose more", float(path_loss_38901("SMa", 525.0, 20, 1.5, 2.14, False, h_bldg=12)[0])
      > float(path_loss_38901("SMa", 525.0, 20, 1.5, 2.14, False, h_bldg=5)[0]))
ex = os.path.join(ROOT, "examples")
_cfg = json.load(open(os.path.join(ex, "project_n77.json"), encoding="utf-8"))
def _load(**site):
    c = json.loads(json.dumps(_cfg)); [s.update(site) for s in c["sites"]]
    f = os.path.join(ex, "_sma_test.json")
    try:
        with open(f, "w", encoding="utf-8") as fh:
            json.dump(c, fh)
        return planner.load_project(f)
    finally:
        os.remove(f)
_p = _load(scenario="SMa"); _g, _s = _p["grid"], _p["sectors"][0]
_X, _Y = _g.centres(); _z = (_g.dsm - _g.dtm)[_g.buildings & (np.hypot(_X - _s.x, _Y - _s.y) <= 1000)]
near("roof height is measured from the height data", _s.roof_height_m, float(np.clip(np.median(_z[_z > 2]), 5, 50)), 0.051)
check("roof_height_m in the project wins", _load(scenario="SMa", roof_height_m=9)["sectors"][0].roof_height_m == 9)
for bad, label in ((dict(scenario="UMa", roof_height_m=9), "roof height without SMa is refused"), (dict(scenario="SMa", roof_height_m=2), "roof height outside 5-50 m is refused")):
    try:
        _load(**bad); check(label, False)
    except ConfigError:
        check(label, True)
_g.has_footprints = False
try:
    planner.roof_height(_g, {"name": "M"}, _s.x, _s.y); check("no outlines and no roof height: asks for it", False)
except ConfigError:
    check("no outlines and no roof height: asks for it", True)
_p = _load(scenario="SMa", height_m=8, roof_height_m=9)
check("mast below the roofs gives a warning", any("not above" in w for w in planner.validity_warnings(_p)))

print("--- independent line-of-sight check on the example site")
P = planner.load_project(os.path.join(ex, "project_n77.json"))
G = P["grid"]; sec = P["sectors"][0]
pp = analyse_paths(G, sec.x, sec.y, sec.height_m, 1.5, fc_ghz=3.9)
rng = np.random.default_rng(3)
X, Y = G.centres()
cand = np.argwhere(np.hypot(X - sec.x, Y - sec.y) > 20)
pick = cand[rng.choice(len(cand), 600, replace=False)]
z_tx = float(G.sample(G.dtm, sec.x, sec.y)) + sec.height_m
agree = 0
for r_, c_ in pick:
    x1, y1 = X[r_, c_], Y[r_, c_]
    L = math.hypot(x1 - sec.x, y1 - sec.y)
    s = np.arange(2.0, L - 0.5 * G.res, 0.25)
    xs, ys = sec.x + (x1 - sec.x) * s / L, sec.y + (y1 - sec.y) * s / L
    zr = G.dtm[r_, c_] + 1.5
    line = z_tx + (zr - z_tx) * s / L - s * (L - s) / (2 * 4 / 3 * 6371e3)
    own = G.buildings[r_, c_]
    hb = G.sample(G.buildings, xs, ys, fill=0) > 0
    if own:                                         # drop the receiver's own building run
        k = len(s) - 1
        while k >= 0 and hb[k]:
            k -= 1
        keep = np.arange(len(s)) <= k
    else:
        keep = np.ones(len(s), bool)
    blocked = np.any(((G.sample(G.dsm, xs, ys) > line) & hb & ((G.sample(G.dsm, xs, ys) - G.sample(G.dtm, xs, ys)) > 2)
                      | (G.sample(G.dtm, xs, ys) > line)) & keep)
    agree += blocked == bool(pp["blocked_building"][r_, c_] or pp["blocked_terrain"][r_, c_])
check("ray method agrees with brute-force 0.25 m line sampling on >= 97% of 600 random pixels",
      agree / len(pick) >= 0.97, f"{100 * agree / len(pick):.1f}%")

print("--- files for QGIS")
wd = os.path.join(TMP, "ex"); shutil.copytree(ex, wd, ignore=shutil.ignore_patterns("out*"))
_, res, summ = planner.cmd_run(os.path.join(wd, "project_n77.json"), quiet=True)
od = os.path.join(wd, "out_n77")
import rasterio
with rasterio.open(os.path.join(od, "rsrp_dbm.tif")) as d:
    check("RSRP GeoTIFF in EPSG:27700 on the terrain grid", d.crs.to_epsg() == 27700 and d.res == (2.0, 2.0)
          and d.bounds.left == 451000 and d.bounds.top == 207900)
    near("GeoTIFF values match the prediction", float(np.nanmax(np.abs(d.read(1) - res["rsrp"].astype("float32")))), 0, 1e-4)
ok = True
for q in [f for f in os.listdir(od) if f.endswith(".qml")]:
    try:
        root = ET.parse(os.path.join(od, q)).getroot(); ok &= root.find("pipe/rasterrenderer") is not None
    except ET.ParseError:
        ok = False
check("every output has a parseable QGIS .qml style", ok and len([f for f in os.listdir(od) if f.endswith(".qml")]) == 6)
check("summary marked DRAFT with indoor and outdoor statistics", summ["status"].startswith("DRAFT")
      and {"all", "outdoor", "indoor"} <= set(summ["areas"]))
from rasterio.warp import transform as tr
lon, lat = tr("EPSG:27700", "EPSG:4326", [452000 - 440], [207000 + 420])
cfg = json.load(open(os.path.join(wd, "project_n77.json")))
cfg["sites"][0].pop("x"); cfg["sites"][0].pop("y"); cfg["sites"][0]["lat"], cfg["sites"][0]["lon"] = lat[0], lon[0]
json.dump(cfg, open(os.path.join(wd, "ll.json"), "w"))
s0 = planner.load_project(os.path.join(wd, "ll.json"))["sectors"][0]
near("site given as lat/lon lands on the same BNG point", math.hypot(s0.x - 451560, s0.y - 207420), 0, 0.5)
cfg["sites"][0]["lon"] = 0.5
json.dump(cfg, open(os.path.join(wd, "bad.json"), "w"))
try:
    planner.load_project(os.path.join(wd, "bad.json")); check("site outside the rasters rejected", False)
except ConfigError:
    check("site outside the rasters rejected", True)

cwd_ = os.getcwd(); os.chdir(TMP)
with open(os.devnull, "w") as nul:
    import contextlib
    with contextlib.redirect_stdout(nul): planner.cmd_profile(os.path.join(wd, "project_n77.json"), "M1-A", 451600, 207600, "p.png")
check("profile saves to a plain file name in the current folder", os.path.exists("p.png")); os.chdir(cwd_)

import dataclasses
g3 = dataclasses.replace(P["st"], ue_gain_dbi=3.0, ue_eirp_dbm=None)
b0 = predict(P["grid"], P["sectors"], dataclasses.replace(P["st"], ue_gain_dbi=0.0, ue_eirp_dbm=None), dict(res["paths"]) if "paths" in res else None)
b3 = predict(P["grid"], P["sectors"], g3, b0["paths"])
d_ = lambda k: b3[k] - b0[k]
check("3 dBi device antenna: RSRP and uplink up by exactly 3 dB, SINR by 0-3 dB (interference rises too)",
      np.nanmax(abs(d_("rsrp") - 3)) < 1e-9 and np.nanmax(abs(d_("ul_snr") - 3)) < 1e-9 and np.nanmin(d_("sinr")) > -1e-9 and np.nanmax(d_("sinr")) < 3 + 1e-9 and g3.ue_eirp_dbm == 26,
      f"SINR +{np.nanmin(d_('sinr')):.2f} to +{np.nanmax(d_('sinr')):.2f} dB")

print("--- saved paths")
import time
cdir = os.path.join(TMP, "paths"); st_ = P["st"]; g_ = P["grid"]; s_ = P["sectors"]
t0 = time.time(); one = predict(g_, s_, st_, planner.PathCache(g_, st_, cdir)); t1 = time.time() - t0
t0 = time.time(); two_ = predict(g_, s_, st_, planner.PathCache(g_, st_, cdir)); t2 = time.time() - t0
check("saved paths give the same maps", all(np.array_equal(one[k], two_[k], equal_nan=True) for k in ("rsrp", "sinr", "ul_snr", "state")) and len(os.listdir(cdir)) == 2, f"{t1:.1f} s, then {t2:.1f} s")
g2 = dataclasses.replace(g_, dsm=g_.dsm + 0.5)
key_ = (s_[0].x, s_[0].y, s_[0].height_m)
check("saved paths aren't reused for other terrain, frequency or height",
      key_ in planner.PathCache(g_, st_, cdir) and key_ not in planner.PathCache(g2, st_, cdir)
      and key_ not in planner.PathCache(g_, dataclasses.replace(st_, fc_ghz=2.1), cdir) and (key_[0], key_[1], key_[2] + 1) not in planner.PathCache(g_, st_, cdir))

print("--- reach by distance and LIDAR download (no network used)")
rg = summ["coverage_by_distance"]
check("coverage by distance is in the summary and falls from the first ring to the last", len(rg) >= 2 and rg[0]["pct"] >= rg[-1]["pct"], str([q["pct"] for q in rg]))
import fetch_ea, io, contextlib
rs = np.random.default_rng(3); yy, xx = np.mgrid[0:120, 0:120].astype(float)
gnd = 20 + 0.02 * xx; noise = lambda s: rs.normal(0, s, gnd.shape); first = gnd + noise(.03); last = first + noise(.02)
house = (yy >= 20) & (yy < 28) & (xx >= 20) & (xx < 30); roof = gnd + 7 - 0.6 * np.abs(yy - 23.5)      # 8 x 10 m pitched roof
shed = (yy >= 60) & (yy < 90) & (xx >= 70) & (xx < 110)                                             # 30 x 40 m flat roof
tree = np.hypot(yy - 60, xx - 30) < 12
for a_ in (first, last): a_[house] = (roof + noise(.03))[house]; a_[shed] = (gnd + 9 + noise(.03))[shed]
first[tree] = (gnd + 10 + noise(1.5))[tree]; last[tree] = (gnd + np.where(rs.random(gnd.shape) < .5, 8, 0) + noise(1.5))[tree]
bm = fetch_ea.building_mask(gnd, first, last)
check("LIDAR outlines: house and shed found, tree rejected, open ground clean",
      bm[house].mean() > .75 and bm[shed].mean() > .95 and bm[tree].mean() < .02 and bm[~(house | shed | tree)].mean() < .01,
      f"house {bm[house].mean():.2f} shed {bm[shed].mean():.2f} tree {bm[tree].mean():.2f}")
from rasterio.io import MemoryFile
from rasterio.transform import from_origin as fo
import re as _re
calls = []
def fake(url, tries=5):
    calls.append(url)
    if "GetCapabilities" in url:
        return ("<wcs:CoverageId>u__Lidar_Composite_Hillshade</wcs:CoverageId>" + "".join(f"<wcs:CoverageId>u__Lidar_Composite_{w}_1m</wcs:CoverageId>" for _, w in fetch_ea.LAYERS.values())).encode()
    a, c, b, d = map(int, _re.findall(r"\((\d+),(\d+)\)", url)[0] + _re.findall(r"\((\d+),(\d+)\)", url)[1])
    v = np.add.outer(np.arange(d, b, -1) - 0.5, (np.arange(a, c) + 0.5) * 0.001).astype("float32") / 1000
    with MemoryFile() as mf:
        with mf.open(driver="GTiff", height=d - b, width=c - a, count=1, dtype="float32", crs="EPSG:27700", transform=fo(a, d, 1, 1)) as ds: ds.write(v, 1)
        return mf.read()
real, fetch_ea._get = fetch_ea._get, fake
fd = os.path.join(TMP, "ea"); fp_ = fetch_ea.fetch(400100, 300200, 500, fd, tile_m=200, say=lambda *_: None)
with rasterio.open(fp_["dsm"]) as ds:
    v = ds.read(1); Xc = ds.bounds.left + np.arange(500) + .5; Yc = ds.bounds.top - np.arange(500) - .5
    check("fetch: tiles join into one square centred on the site, every pixel in place",
          ds.bounds[:2] == (399850, 299950) and v.shape == (500, 500) and np.allclose(v, np.add.outer(Yc, Xc * .001) / 1000, atol=1e-3))
n0 = len(calls); fetch_ea.fetch(400100, 300200, 500, fd, tile_m=200, say=lambda *_: None)
check("fetch: a second run downloads nothing", len(calls) == n0)
try:
    fetch_ea.fetch(400900, 300200, 500, fd, say=lambda *_: None); bad_ = False
except ValueError: bad_ = True
check("fetch: won't mix a different area into the same folder", bad_)
fetch_ea._get = lambda u, tries=5: json.dumps({"result": {"country": "Wales", "postcode": "X", "eastings": 1, "northings": 1}}).encode()
errs_ = 0
for pc in ("CF10 1AA", "not a postcode"):
    try: fetch_ea.postcode_xy(pc)
    except ValueError: errs_ += 1
check("fetch: postcodes outside England, or malformed, are refused", errs_ == 2)
fetch_ea._get = real

print("--- coverage totals, missing LIDAR, map checks, interference allowance")
import rasterio as rio_
from rasterio.transform import from_origin as fo_, Affine as Af_
from geo import load_grid
wd2 = os.path.join(TMP, "fixes"); os.makedirs(wd2, exist_ok=True)
def tifs_(name, arr_dtm, arr_dsm, crs=("EPSG:27700", "EPSG:27700"), tf=None):
    out_ = []
    for k_, a_, c_ in (("dtm", arr_dtm, crs[0]), ("dsm", arr_dsm, crs[1])):
        p_ = os.path.join(wd2, f"{name}_{k_}.tif"); out_.append(p_)
        with rio_.open(p_, "w", driver="GTiff", height=a_.shape[0], width=a_.shape[1], count=1, dtype="float32", crs=c_,
                       transform=tf or fo_(400000, 300400, 2, 2), nodata=-9999) as d_:
            d_.write(a_.astype("float32"), 1)
    return out_
z_ = np.full((200, 200), 30.0)
for name_, kw_, why_ in (("crs", dict(crs=("EPSG:27700", "EPSG:32630")), "DTM and DSM in different coordinate systems"),
                         ("deg", dict(crs=("EPSG:4326", "EPSG:4326"), tf=fo_(-1.5, 52.0, 1e-5, 1e-5)), "rasters in degrees"),
                         ("south", dict(tf=Af_(2, 0, 400000, 0, 2, 300000)), "south-up rasters")):
    try:
        load_grid(*tifs_(name_, z_, z_, **kw_)); check(f"refused: {why_}", False)
    except ValueError as e_:
        check(f"refused: {why_}", True, str(e_)[:70])
hole_ = z_.copy(); hole_[80:120, 150:190] = -9999                       # 40 x 40 px with no data: 4% of the map
dtm_p, dsm_p = tifs_("hole", z_, hole_)
gh_ = load_grid(dtm_p, dsm_p)
near("missing LIDAR remembered: 4% of the map", 100 * float(gh_.missing.mean()), 4.0, 1e-9)
near("missing LIDAR survives 2 m to 4 m resampling", 100 * float(load_grid(dtm_p, dsm_p, resolution_m=4).missing.mean()), 4.0, 1e-9)
json.dump({"type": "FeatureCollection", "features": []}, open(os.path.join(wd2, "none.geojson"), "w"))
pj_ = {"name": "fixes", "dtm": os.path.basename(dtm_p), "dsm": os.path.basename(dsm_p), "frequency_ghz": 2.14, "max_range_m": 150,
       "sites": [{"name": "M", "x": 400200, "y": 300200, "height_m": 20, "sectors": [{"name": "O", "tx_power_dbm": 30, "gain_dbi": 0,
                  "hpbw_h_deg": "omni", "hpbw_v_deg": 65, "tilt_deg": 0, "tech": "lte", "bandwidth_mhz": 20, "channel": "a"}]}], "output": "o1"}
json.dump(pj_, open(os.path.join(wd2, "p1.json"), "w"))
with open(os.devnull, "w") as nul:
    with contextlib.redirect_stdout(nul):
        _, r1_, s1_ = planner.cmd_run(os.path.join(wd2, "p1.json"))
inside_ = math.pi * 150 ** 2 / 400 ** 2
near("area beyond max_range_m counted as not predicted (whole map assessed)", s1_["areas"]["all"]["pct_not_predicted"], 100 * (1 - inside_), 0.6)
check("... and as not covered: RSRP coverage can't exceed the predicted share", s1_["areas"]["all"]["rsrp"]["pct_at_or_above"] <= 100 * inside_ + 0.6,
      f"{s1_['areas']['all']['rsrp']['pct_at_or_above']}% covered, {100 * inside_:.1f}% predicted")
check("run warns about the area beyond range and the missing LIDAR, and writes lidar_missing.tif",
      any("beyond max_range_m" in w for w in s1_["warnings"]) and any("no LIDAR data" in w for w in s1_["warnings"])
      and abs(s1_["lidar_missing_pct"] - 4.0) < 1e-6 and os.path.exists(os.path.join(wd2, "o1", "lidar_missing.tif")))
fin_ = np.isfinite(r1_["sinr"])
near("default 3 dB interference allowance: SINR = SNR - 3 dB with one mast", float(np.nanmax(np.abs(r1_["sinr"][fin_] - r1_["snr"][fin_] + 3))), 0, 1e-9)
check("summary records the allowance", s1_["interference_allowance_db"] == 3.0)
both_ = (r1_["rsrp"] >= -105) & (r1_["sinr"] >= 0) & (r1_["ul_snr"] >= 0)
near("'all targets' share includes SINR", s1_["pct_area_all_targets_ok"], round(100 * float(both_.mean()), 1), 0)
pj_.update(interference_allowance_db=0, output="o2"); json.dump(pj_, open(os.path.join(wd2, "p2.json"), "w"))
r2_ = predict(*(lambda P_: (P_["grid"], P_["sectors"], P_["st"]))(planner.load_project(os.path.join(wd2, "p2.json"))))
near("allowance 0: SINR = SNR (noise only)", float(np.nanmax(np.abs(r2_["sinr"] - r2_["snr"]))), 0, 1e-9)
pj_.update(interference_allowance_db=-3); json.dump(pj_, open(os.path.join(wd2, "p3.json"), "w"))
try:
    planner.load_project(os.path.join(wd2, "p3.json")); check("negative interference allowance refused", False)
except ConfigError:
    check("negative interference allowance refused", True)

print("--- test ladder: 14 made-up LIDAR scenes, simplest first, against hand sums (tests/test_ladder.py)")
sys.path.insert(0, HERE)
import test_ladder
for s_ in test_ladder.run_all(os.path.join(TMP, "ladder")):
    if "roof" in s_:
        near(f"ladder {s_['n']:2d} {s_['title']}: typical roof height", s_["roof"][0], s_["roof"][1], 0)
    for q_ in s_["rows"]:
        for what_, got_, want_ in q_["checks"]:
            near(f"ladder {s_['n']:2d} {s_['title']}, {q_['d']:.0f} m: {what_}", got_, want_, 0.25)

print(f"\n{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
