# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Seneca Enterprise Ltd. Part of Seneca Radio Planner; see LICENSE.
"""Environment Agency 1 m LIDAR for a site in England, and building outlines derived from it.

Downloads three National LIDAR composites (Open Government Licence v3) through the public WCS:
  dtm.tif       bare-earth ground
  dsm.tif       first-return surface: roofs and tree tops
  dsm_last.tif  last-return surface: used only to tell roofs from trees
then writes buildings.geojson. Trees let some pulses through and are rough; roofs are solid and
smooth. The outlines are an estimate: use OS or OpenStreetMap footprints when you have them.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.parse
import urllib.request

import numpy as np

BASE = "https://environment.data.gov.uk/spatialdata/{}/wcs"
LAYERS = {"dtm": ("lidar-composite-digital-terrain-model-dtm-1m", "Elevation_DTM"),
          "dsm": ("lidar-composite-digital-surface-model-first-return-dsm-1m", "Elevation_FZ_DSM"),
          "dsm_last": ("lidar-composite-digital-surface-model-last-return-dsm-1m", "Elevation_LZ_DSM")}
ATTRIBUTION = "Contains Environment Agency information (c) Environment Agency and database right. Open Government Licence v3.0."


def _get(url, tries=5):
    """One request at a time. If the service says 429 (too many requests), wait as long as it asks."""
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "outdoor-rf-planner"}), timeout=180) as r:
                return r.read()
        except OSError as e:
            code = getattr(e, "code", None)
            if k == tries - 1 or (code and code != 429 and code < 500):
                raise
            asked = (getattr(e, "headers", None) or {}).get("Retry-After", "")
            wait = int(asked) if str(asked).isdigit() else (30 if code == 429 else 3) * (k + 1)
            if wait > 300:
                raise OSError(f"the service asked for a {wait} s wait; try again later") from e
            time.sleep(wait)


def postcode_xy(postcode):
    """British National Grid position of a postcode centre (postcodes.io, ONS data). Sends only the postcode."""
    pc = re.sub(r"\s+", "", postcode).upper()
    if not re.fullmatch(r"[A-Z]{1,2}\d[A-Z\d]?\d[A-Z]{2}", pc):
        raise ValueError(f"{postcode!r} is not a full UK postcode")
    r = json.loads(_get("https://api.postcodes.io/postcodes/" + urllib.parse.quote(pc)))["result"]
    if r.get("country") != "England":
        raise ValueError(f"{r['postcode']} is in {r.get('country')}: this data covers England only")
    return float(r["eastings"]), float(r["northings"])


def fetch(x, y, size_m, out_dir, tile_m=2000, say=print):
    """Download the three layers for a size_m square centred on (x, y), EPSG:27700. Returns file paths."""
    import rasterio
    from rasterio.io import MemoryFile
    from rasterio.transform import from_origin
    if not 200 <= size_m <= 10_000:
        raise ValueError("size must be 200-10000 m")
    n = int(round(size_m)); x0, y0 = int(round(x - n / 2)), int(round(y - n / 2))
    os.makedirs(out_dir, exist_ok=True)
    boxes = [(a, b, min(a + tile_m, x0 + n), min(b + tile_m, y0 + n)) for a in range(x0, x0 + n, tile_m) for b in range(y0, y0 + n, tile_m)]
    paths = {}
    for key, (name, want) in LAYERS.items():
        p = paths[key] = os.path.join(out_dir, key + ".tif")
        if os.path.exists(p):                                  # finished earlier: files are only written when complete
            with rasterio.open(p) as ds:
                if ds.shape == (n, n) and ds.bounds.left == x0 and ds.bounds.bottom == y0 and ds.tags().get("source") == name:
                    say(f"  {key}: already downloaded")
                    continue
            raise ValueError(f"{p} exists but covers a different area; use another folder")
        svc = BASE.format(name)
        caps = _get(svc + "?service=WCS&version=2.0.1&request=GetCapabilities").decode("utf-8", "replace")
        cid = next((c for c in re.findall(r"<wcs:CoverageId>([^<]+)", caps) if want in c), None)
        if cid is None:
            raise OSError(f"{name}: elevation layer not found; the Environment Agency may have renamed it")

        def one(bx):
            a, b, c, d = bx
            raw = _get(f"{svc}?service=WCS&version=2.0.1&request=GetCoverage&CoverageId={cid}&format=image/tiff&subset=E({a},{c})&subset=N({b},{d})")
            with MemoryFile(raw) as mf, mf.open() as ds:
                if ds.crs.to_epsg() != 27700 or ds.shape != (d - b, c - a) or abs(ds.bounds.left - a) > 0.01 or abs(ds.bounds.top - d) > 0.01:
                    raise OSError(f"{name}: unexpected tile {ds.crs} {ds.shape} {ds.bounds}")
                v = ds.read(1, masked=True).astype("float32").filled(np.nan)
            return bx, np.where((v < -100) | (v > 2000), np.nan, v), len(raw)
        full = np.full((n, n), np.nan, "float32"); size = 0
        for (a, b, c, d), v, k in map(one, boxes):
            full[y0 + n - d:y0 + n - b, a - x0:c - x0] = v; size += k
        gaps = float(np.isnan(full).mean())
        if gaps == 1:
            raise OSError(f"{name}: no data here. The LIDAR composite covers England only, with some gaps")
        with rasterio.open(p + ".part", "w", driver="GTiff", height=n, width=n, count=1, dtype="float32", crs="EPSG:27700", nodata=np.nan,
                           transform=from_origin(x0, y0 + n, 1, 1), compress="deflate", predictor=3, tiled=True) as ds:
            ds.write(full, 1); ds.update_tags(source=name, attribution=ATTRIBUTION)
        os.replace(p + ".part", p)
        say(f"  {key}: {size / 1e6:.0f} MB downloaded, {np.nanmin(full):.1f} to {np.nanmax(full):.1f} m, gaps {100 * gaps:.2f}%")
    return paths


def _box(a, k):
    """Mean over a (2k+1) square window, edges handled by shrinking the window."""
    def run(v):
        c = np.cumsum(np.pad(v, ((1, 0), (0, 0))), axis=0); i = np.arange(v.shape[0])
        return c[np.minimum(i + k + 1, v.shape[0])] - c[np.maximum(i - k, 0)]
    s = run(run(a.astype(float)).T).T; w = run(run(np.ones(a.shape)).T).T
    return s / w


def building_mask(dtm, dsm, last, res=1.0, min_height=2.2, min_area=20):
    """True where the surface is a roof: raised in the last return, little gap between returns, and smooth."""
    from rasterio.features import sieve
    z = [np.where(np.isnan(a), dtm, a) for a in (dtm, dsm, last)]
    ground = np.where(np.isnan(z[0]), np.nanmin(z[0]), z[0]); first, last_ = z[1], z[2]
    first = np.where(np.isnan(first), ground, first); last_ = np.where(np.isnan(last_), ground, last_)
    raised = (last_ - ground) > min_height
    # curvature across each pixel in four directions, taking the smoothest: ridges and eaves are straight, canopy isn't
    p = np.pad(last_, 1, mode="edge"); m = p[1:-1, 1:-1]
    curv = np.min([np.abs(p[1 + a:p.shape[0] - 1 + a, 1 + b:p.shape[1] - 1 + b] + p[1 - a:p.shape[0] - 1 - a, 1 - b:p.shape[1] - 1 - b] - 2 * m)
                   for a, b in ((0, 1), (1, 0), (1, 1), (1, -1))], axis=0)
    # a roof has a smooth, solid middle and rough edges: find the middle, then grow it back out to the eaves
    flat = raised & (curv < 0.4) & ((first - last_) < 0.5)
    core = flat & (_box(flat, 1) > 0.85)                           # at least 8 of 9 pixels
    core = sieve(core.astype("uint8"), max(2, int(6 / res ** 2)), connectivity=4).astype(bool) & core
    b = (_box(core, 2) > 1e-6) & raised & ((first - last_) < 1.5)
    b = _box(b, 1) > 0.5                                           # tidy ragged edges and single-pixel holes
    return sieve(b.astype("uint8"), max(2, int(min_area / res ** 2)), connectivity=4).astype(bool)


def write_buildings(paths, out):
    import rasterio
    from rasterio.features import shapes
    a = {}
    for k in LAYERS:
        with rasterio.open(paths[k]) as ds:
            a[k] = ds.read(1).astype(float); t = ds.transform
    b = building_mask(a["dtm"], a["dsm"], a["dsm_last"], t.a)
    feats = [{"type": "Feature", "properties": {"source": "derived from EA LIDAR"}, "geometry": g}
             for g, v in shapes(b.astype("uint8"), mask=b, transform=t) if v]
    with open(out, "w", encoding="utf-8") as fh:
        json.dump({"type": "FeatureCollection", "crs": {"type": "name", "properties": {"name": "EPSG:27700"}}, "features": feats}, fh)
    tall = (a["dsm"] - a["dtm"]) > 2.2
    return {"outlines": len(feats), "building_pct": round(100 * float(b.mean()), 1), "trees_pct": round(100 * float((tall & ~b).mean()), 1)}
