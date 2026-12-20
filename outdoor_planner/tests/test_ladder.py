# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Seneca Enterprise Ltd. Part of Seneca Radio Planner; see LICENSE.
"""Ten made-up LIDAR scenes, each adding one thing, run through the outdoor planner exactly like a real
project (GeoTIFF height maps + house outline file + project file), and checked against hand sums.

The hand sums at the bottom are written separately from the planner: plain loops along the path,
the 3GPP TR 38.901 UMa formulas, ITU-R P.526 knife edges and Weissberger foliage loss written out again.

Layout: a strip 760 m east-west, 120 m north-south, 1 m pixels, ground 30 m above sea level.
Mast 20 m high at 100 m from the west end, in the middle of the strip. Devices 1.5 m up.
Omni antenna, 30 dBm, 0 dBi (except step 2), LTE 20 MHz at 2.14 GHz. No safety margin except steps 13-14.

  python tests/test_ladder.py      build the scenes in a temporary folder, run them, print the checks
Also run as part of tests/test_outdoor.py. The picture is drawn by "Test ladder/ladder_picture.py" in the project folder.
"""
import json, math, os, sys, tempfile
import numpy as np, rasterio
from rasterio.transform import from_origin

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import planner, engine                                  # noqa: E402  (the planner under test)

E0, N0, W, H = 400000.0, 300000.0, 760, 120             # south-west corner (British National Grid), size in m
MX, MY, HM = 100.5, 60.5, 20.0                          # mast, local metres, height above ground
F, HU, GROUND = 2.14, 1.5, 30.0
LAM, R43 = 0.299792458 / F, 4 / 3 * 6371000.0
X = np.arange(W) + 0.5; Y = H - (np.arange(H) + 0.5)
XX, YY = np.meshgrid(X, Y)


# ---------------------------------------------------------------- the scenes
def box(x0, x1, y0, y1):
    return (XX >= x0) & (XX < x1) & (YY >= y0) & (YY < y1)


def house(c, x0, depth=8, y0=40, y1=80, h=6.0, pitched=False):
    """Adds a house to the clutter c; returns its outline. Pitched: eaves 5 m, ridge 7.5 m along the middle."""
    m = box(x0, x0 + depth, y0, y1)
    if pitched:
        rise = 1 - np.abs(XX - (x0 + depth / 2)) / (depth / 2)
        c[m] = (5.0 + 2.5 * rise)[m]
    else:
        c[m] = h
    return (x0, x0 + depth, y0, y1)


def trees(c, x0, x1, h, y0=30, y1=90):
    m = box(x0, x1, y0, y1); c[m] = np.maximum(c[m], h)


def bank(g, x, h, half=5):
    return g + np.clip(h - h / half * np.abs(XX - x), 0, None)


OMNI = dict(name="Omni", tx_power_dbm=30, gain_dbi=0, hpbw_h_deg=None, hpbw_v_deg=65, tilt_deg=0)


def street(c, pitched=False):
    return [house(c, x0, pitched=pitched) for x0 in (250, 280, 310, 340, 370)]


def scene(n):
    """Ground, clutter (surface minus ground), house outlines, masts, and the spots to check."""
    g = np.full((H, W), GROUND); c = np.zeros((H, W)); outl = []
    s = dict(n=n, masts=[dict(x=MX, y=MY, sectors=[OMNI])], scenario="UMa", res=1, margin=False, quality=False)
    if n == 1:
        s.update(title="Open ground, flat then rising", what="distance, and ground climbing 10 m from 300 to 500 m: nothing in the way")
        g = GROUND + 10 * np.clip((XX - 300) / 200, 0, 1); spots = [150, 200, 300, 400, 500, 600]
    elif n == 2:
        s.update(title="Three panel antennas", what="antenna pattern: 18 dBi panels, 7 degree beam, 2 degrees down; on, off and behind the beam")
        s["masts"][0]["sectors"] = [dict(name=f"S{k}", tx_power_dbm=30, gain_dbi=18, hpbw_h_deg=65, hpbw_v_deg=7, tilt_deg=2, azimuth_deg=a)
                                    for k, a in ((1, 90), (2, 210), (3, 330))]
        spots = [150, 300, 600, (300, 110), (60, 60)]
    elif n == 3:
        s.update(title="An earth bank", what="a hill: 12 m bank at 300-310 m, bending over its top, no upper limit")
        g = bank(g, 305, 12); spots = [320, 350, 450, 600]
    elif n == 4:
        s.update(title="Two banks, then trees", what="second 10 m bank at 420-430 m and 8 m trees at 450-465 m: two hills, leaves behind a hill")
        g = bank(bank(g, 305, 12), 425, 10); trees(c, 450, 465, 8); spots = [380, 440, 470, 520, 650]
    elif n == 5:
        s.update(title="One house", what="6 m house at 300-308 m: bending over both roof edges, at most the 3GPP built-up figure; one spot indoors")
        outl.append(house(c, 300)); spots = [304, 312, 350, 450, 600]
    elif n == 6:
        s.update(title="Indoors behind another house", what="house at 300-308 m, second house at 330-338 m: spots inside the second one")
        outl += [house(c, 300), house(c, 330)]; spots = [331, 334, 337, 345]
    elif n == 7:
        s.update(title="A street of houses", what="five 6 m houses 30 m apart: shadow behind them, recovery over the open ground after")
        outl += street(c); spots = [330, 382, 420, 500, 650]
    elif n == 8:
        s.update(title="Suburban setting", what="the street of step 7 with the suburban (SMa) formulas; typical roof height measured from the outlines")
        outl += street(c); s["scenario"] = "SMa"; spots = [200, 330, 382, 420, 500, 650]
    elif n == 9:
        s.update(title="A belt of trees", what="20 m deep, 10 m high trees at 300-320 m: loss for each metre of leaves on the path")
        trees(c, 300, 320, 10); spots = [325, 350, 400, 600]
    elif n == 10:
        s.update(title="Trees in front of and behind a house", what="5 m trees at 250-290 m under the path over a 7 m roof (not counted); 9 m trees at 330-345 m behind it (added)")
        outl.append(house(c, 300, h=7.0)); trees(c, 250, 290, 5); trees(c, 330, 345, 9); spots = [255, 320, 350, 400, 600]
    elif n in (11, 12):
        s.update(title="Real-looking street" if n == 11 else "Real-looking street, 2 m pixels",
                 what="the street with pitched roofs, 9 m trees behind, shrubs under 2 m and 10 cm LIDAR noise" if n == 11 else
                 "the same 1 m files run at 2 m, as real projects are: each 2 m block takes the mean ground and the highest point")
        outl += street(c, pitched=True); trees(c, 395, 410, 9); trees(c, 150, 230, 1.2, 70, 110)
        rng = np.random.default_rng(10)
        g = g + rng.normal(0, 0.1, g.shape); c = np.where(c > 0, c + rng.normal(0, 0.1, c.shape), 0)
        spots = [330, 382, 405, 420, 500, 650]
        if n == 12:
            s.update(res=2); s["masts"][0].update(x=101.0, y=61.0); spots = [331, 383, 405, 421, 501, 651]
    elif n == 13:
        s.update(title="Safety margin", what="step 10 in the suburban setting, margin on: 1.28 x the spread, at least 6 dB; larger behind obstacles and indoors")
        outl.append(house(c, 300, h=7.0)); trees(c, 250, 290, 5); trees(c, 330, 345, 9); s.update(scenario="SMa", margin=True)
        spots = [200, 255, 304, 320, 350, 600]
    elif n == 14:
        s.update(title="Two masts: interference and uplink", what="a second mast on the same channel at 660 m: signal quality (SINR) and the phone's signal back (uplink)")
        s["masts"].append(dict(x=660.5, y=MY, sectors=[dict(OMNI, name="Omni2")])); s.update(quality=True, margin=True)
        spots = [150, 300, 380, 500, 600]
    s.update(dtm=g, dsm=g + c, outlines=outl, spots=spots)
    return s


def write(s, folder):
    os.makedirs(folder, exist_ok=True)
    prof = dict(driver="GTiff", height=H, width=W, count=1, dtype="float32", crs="EPSG:27700",
                transform=from_origin(E0, N0 + H, 1, 1), nodata=-9999)
    for k in ("dtm", "dsm"):
        with rasterio.open(os.path.join(folder, k + ".tif"), "w", **prof) as d:
            d.write(s[k].astype("float32"), 1)
    feats = [{"type": "Feature", "properties": {"name": f"house {i + 1}"}, "geometry": {"type": "Polygon", "coordinates": [[
        [E0 + a, N0 + c], [E0 + b, N0 + c], [E0 + b, N0 + d], [E0 + a, N0 + d], [E0 + a, N0 + c]]]}}
        for i, (a, b, c, d) in enumerate(s["outlines"])]
    json.dump({"type": "FeatureCollection", "crs": {"type": "name", "properties": {"name": "EPSG:27700"}}, "features": feats},
              open(os.path.join(folder, "buildings.geojson"), "w"))
    proj = {"name": f"Test ladder step {s['n']}: {s['title']}", "dtm": "dtm.tif", "dsm": "dsm.tif", "buildings": "buildings.geojson",
            "frequency_ghz": F, "resolution_m": s["res"], "o2i_model": "low", "thresholds": {"rsrp": -105, "sinr": 0, "ul_snr": 0},
            "sites": [{"name": f"Mast{k + 1}", "x": E0 + m["x"], "y": N0 + m["y"], "height_m": HM, "scenario": s["scenario"],
                       "sectors": [dict(q, channel="2100", tech="lte", bandwidth_mhz=20) for q in m["sectors"]]}
                      for k, m in enumerate(s["masts"])],
            "output": "out"}
    json.dump(proj, open(os.path.join(folder, "project.json"), "w"), indent=1)
    return os.path.join(folder, "project.json")


# ---------------------------------------------------------------- hand sums (separate from the planner)
def blocks(a, f, how):
    if f == 1:
        return a
    b = a.reshape(H // f, f, W // f, f)
    return {"mean": b.mean(axis=(1, 3)), "max": b.max(axis=(1, 3)), "any": b.any(axis=(1, 3))}[how]


def maps(s):
    """The height maps as the hand sums see them: 1 m, or 2 m blocks (mean ground, highest surface, any house)."""
    inside = np.zeros((H, W), bool)
    for a, b, c, d in s["outlines"]:
        inside |= box(a, b, c, d)
    f = s["res"]
    return blocks(s["dtm"].astype("float32").astype(float), f, "mean"), blocks(s["dsm"].astype("float32").astype(float), f, "max"), blocks(inside, f, "any")


def roof(s):
    dtm, dsm, bl = maps(dict(s, res=1)); z = (dsm - dtm)[bl]; z = z[z > 2]
    return round(float(np.clip(np.median(z), 5, 50)), 1)


def pl38901(scn, d2, los, hroof):
    hb, hu = HM, HU                                       # as 38.901: mast height above its own ground, not the height difference
    d3 = math.hypot(d2, hb - hu)
    if scn == "UMa":
        dbp = 4 * (hb - 1) * (hu - 1) * F * 1e9 / 299792458
        pl = 28 + 22 * math.log10(d3) + 20 * math.log10(F) if d2 <= dbp else \
            28 + 40 * math.log10(d3) + 20 * math.log10(F) - 9 * math.log10(dbp ** 2 + (hb - hu) ** 2)
        nl = 13.54 + 39.08 * math.log10(d3) + 20 * math.log10(F) - 0.6 * (hu - 1.5)
        sig = (4.0, 6.0)
    else:                                                 # SMa: the rural macro (RMa) formulas with the measured roof height, 20 m streets
        h, Wst = hroof, 20.0
        dbp = 2 * math.pi * hb * hu * F * 1e9 / 299792458
        p1 = lambda d: 20 * math.log10(40 * math.pi * d * F / 3) + min(0.03 * h ** 1.72, 10) * math.log10(d) - min(0.044 * h ** 1.72, 14.77) + 0.002 * math.log10(h) * d
        pl = p1(d3) if d2 <= dbp else p1(math.hypot(dbp, hb - hu)) + 40 * math.log10(d3 / math.hypot(dbp, hb - hu))
        nl = (161.04 - 7.1 * math.log10(Wst) + 7.5 * math.log10(h) - (24.37 - 3.7 * (h / hb) ** 2) * math.log10(hb)
              + (43.42 - 3.1 * math.log10(hb)) * (math.log10(d3) - 3) + 20 * math.log10(F) - (3.2 * math.log10(11.75 * hu) ** 2 - 4.97))
        sig = (4.0 if d2 <= dbp else 6.0, 8.0)
    return (pl, sig[0]) if los else (max(pl, nl), sig[1])


def J(v):
    return 0.0 if v <= -0.78 else 6.9 + 20 * math.log10(math.sqrt((v - 0.1) ** 2 + 1) + v - 0.1)


def weissberger(d):
    return 0.45 * F ** 0.284 * d if d <= 14 else 1.33 * F ** 0.284 * d ** 0.588


def o2i_low():
    return 5 - 10 * math.log10(0.3 * 10 ** (-(2 + 0.2 * F) / 10) + 0.7 * 10 ** (-(5 + 4 * F) / 10)) + 0.5 * 5


def pattern(sec, brg, el):
    if sec.get("hpbw_h_deg") is None:
        ah = 0.0
    else:
        a = (brg - sec["azimuth_deg"] + 180) % 360 - 180; ah = -min(12 * (a / sec["hpbw_h_deg"]) ** 2, 30)
    av = -min(12 * ((el + sec["tilt_deg"]) / sec["hpbw_v_deg"]) ** 2, 30)
    return sec["gain_dbi"] - min(-(av + ah), 30)


def path(s, mast, x, y, mp=None):
    """Signal from one mast to local (x, y), worked out along the path with plain loops."""
    dtm, dsm, bl = mp or maps(s); f = s["res"]
    cell = lambda a, px, py: a[int((H - py) // f), int(px // f)]
    mx, my = mast["x"], mast["y"]
    L = math.hypot(x - mx, y - my); n = int(round(L / f))
    zt = cell(dtm, mx, my) + HM; zr = cell(dtm, x, y) + HU; indoor = bool(cell(bl, x, y))
    pts = []                                              # (distance, hard top, tree top or None, ground, building?)
    for k in range(1, n):
        d = k * f
        if d < 2:                                         # the mast's own pixel and the first 2 m are ignored
            continue
        px, py = mx + (x - mx) * d / L, my + (y - my) * d / L
        gz, top = cell(dtm, px, py), cell(dsm, px, py); clut = top - gz > 2.0; b = bool(cell(bl, px, py)) and clut
        pts.append((d, top if b else gz, top if (clut and not cell(bl, px, py)) else None, gz, b))
    if indoor:                                            # indoors: the device's own building is not an obstacle
        while pts and pts[-1][4]:
            pts.pop()
    line = lambda d, a, za, b, zb: za + (zb - za) * (d - a) / (b - a) - (d - a) * (b - d) / (2 * R43)
    nu = lambda d, z, a, za, b, zb: (z - line(d, a, za, b, zb)) * math.sqrt(2 * (b - a) / (LAM * (d - a) * (b - d)))
    D = L
    v, dp, zp = max(((nu(d, z, 0, zt, D, zr), d, z) for d, z, *_ in pts), default=(-9, 0, 0))
    jm = J(v)
    if v > -0.78:                                         # the worst edge on each side of it, 5 m or more away
        jl = max([J(nu(d, z, 0, zt, dp, zp)) for d, z, *_ in pts if d <= dp - 5], default=0.0)
        jr = max([J(nu(d, z, dp, zp, D, zr)) for d, z, *_ in pts if d >= dp + 5], default=0.0)
        jm += (1 - math.exp(-jm / 6)) * (jl + jr)
    blocked = v > 0
    leaves = 0.0
    for d, _, t, gz, _ in pts:                            # leaves: on the path over the worst edge if blocked
        if t is None:
            continue
        ln = (line(d, 0, zt, dp, zp) if d < dp else line(d, dp, zp, D, zr)) if (blocked and d != dp) else line(d, 0, zt, D, zr)
        leaves += f * ((t > ln) and (gz <= ln))
    above = [(d, b) for d, z, t, gz, b in pts if z > line(d, 0, zt, D, zr)]
    hill = any(not b for d, b in above)
    count, last_d, last_b = 0, None, None                 # separate obstacles: ground within 10 m of the last one is the same hill
    for d, b in above:
        new_run = last_d is None or d - last_d > f + 1e-9
        if new_run and (b or last_d is None or d - last_d > 10.0 or last_b):
            count += 1
        last_d, last_b = d, b
    hr = roof(s) if s["scenario"] == "SMa" else None
    los, slos = pl38901(s["scenario"], L, True, hr); nlos, snlos = pl38901(s["scenario"], L, False, hr)
    fol = weissberger(leaves)
    if hill:
        pl = los + jm + min(fol, max(nlos - los, 0))
        if count > 1:
            pl = max(pl, nlos)
        sig = snlos
    else:
        pl = min(los + jm + fol, nlos)
        sig = snlos if (blocked or (leaves > 0 and los + jm + fol >= nlos)) else slos
    if indoor:
        pl += o2i_low(); sig = math.hypot(sig, 4.4)
    el = math.degrees(math.atan2(zr - zt, L)); brg = math.degrees(math.atan2(x - mx, y - my)) % 360
    g = max(pattern(q, brg, el) for q in mast["sectors"])
    return dict(power=30 + g - pl, rsrp=30 - 10 * math.log10(1200) + g - pl, pl_gain=pl - g, los=los, nlos=nlos, j=jm, leaves=leaves,
                indoor=indoor, gain=g, blocked=blocked, hill=hill, count=count, sigma=sig, free=30 - 10 * math.log10(1200) + g - los)


def hand(s, x, y=None, mp=None):
    """Everything at one spot: strongest mast, margin, signal quality and uplink as the planner defines them."""
    y = s["masts"][0]["y"] if y is None else y
    mp = mp or maps(s); P = [path(s, m, x, y, mp) for m in s["masts"]]; best = max(P, key=lambda q: q["rsrp"])
    margin = 1.2815515655446004 * max(best["sigma"], 6.0) if s["margin"] else 0.0
    n_dl = -174 + 10 * math.log10(100 * 12 * 15e3) + 7.0; n_ul = -174 + 10 * math.log10(10 * 12 * 15e3) + 5.0
    interf = sum(10 ** (q["power"] / 10) for q in P if q is not best)
    sinr = best["power"] - margin - 10 * math.log10(interf + 10 ** ((n_dl + 3.0) / 10))   # 3 dB interference allowance (default)
    ul = 23.0 - best["pl_gain"] - margin - n_ul
    return dict(best, rsrp_planned=best["rsrp"] - margin, margin=margin, sinr=sinr, ul=ul)


# ---------------------------------------------------------------- run
def run_all(folder=None):
    folder = folder or tempfile.mkdtemp(prefix="ladder_")
    for n in range(1, 15):
        s = scene(n); pj = write(s, os.path.join(folder, f"step{n:02d}"))
        P = planner.load_project(pj); g = P["grid"]; mp = maps(s)
        r = engine.predict(g, P["sectors"], P["st"]); s["map"] = r["rsrp"] + r["margin"]; s["grid"] = g; s["rows"] = []
        r0 = int(round(float(g.rc(E0 + 300, N0 + s['masts'][0]['y'])[0]))); s['margin_row'] = r['margin'][r0]; s['sinr_row'] = r['sinr'][r0]
        my0 = s["masts"][0]["y"]
        for sp in s["spots"]:
            off = 0.0 if s["res"] == 2 else 0.5
            x, y = (sp + off, my0) if np.isscalar(sp) else (sp[0] + 0.5, sp[1] + 0.5)
            rr, cc = (int(round(float(t))) for t in g.rc(E0 + x, N0 + y))
            h = hand(s, x, y, mp); m0 = s["masts"][0]
            q = dict(step=n, x=x, y=y, d=math.hypot(x - m0["x"], y - m0["y"]), got=float(s["map"][rr, cc]), want=h["rsrp"],
                     **{k: h[k] for k in ("los", "nlos", "j", "leaves", "indoor", "gain", "blocked", "hill", "free", "sigma", "count")})
            checks = [("signal", q["got"], h["rsrp"])]
            if s["margin"]:
                checks.append(("margin", float(r["margin"][rr, cc]), h["margin"]))
            if s["quality"]:
                checks += [("quality (SINR)", float(r["sinr"][rr, cc]), h["sinr"]), ("uplink", float(r["ul_snr"][rr, cc]), h["ul"])]
            q["checks"] = checks
            s["rows"].append(q)
        if s["scenario"] == "SMa":
            s["roof"] = (P["sectors"][0].roof_height_m, roof(s))
        yield s


if __name__ == "__main__":
    S = list(run_all()); bad = tot = 0; out = []
    for s in S:
        print(f"\nStep {s['n']}: {s['title']}  ({s['what']})" + (f"  [roof height: planner {s['roof'][0]}, hand {s['roof'][1]}]" if "roof" in s else ""))
        for q in s["rows"]:
            for name, got, want in q["checks"]:
                ok = abs(got - want) <= 0.25; bad += not ok; tot += 1
                print(f"  {'PASS' if ok else 'FAIL'}  {q['d']:5.0f} m  {name:15s} planner {got:7.2f}  hand {want:7.2f}  diff {got - want:+.2f} dB"
                      + (f"  | open-ground {q['free']:7.2f}  bending {q['j']:5.1f}  leaves {q['leaves']:3.0f} m{'  indoors' if q['indoor'] else ''}" if name == "signal" else ""))
            out.append({k: (bool(v) if isinstance(v, (bool, np.bool_)) else v) for k, v in q.items()})
    print(f"\n{tot - bad} of {tot} checks within 0.25 dB of the hand sums ({len(out)} spots, {len(S)} steps)")
    sys.exit(0 if bad == 0 else 1)
