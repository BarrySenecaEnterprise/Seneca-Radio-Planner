# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Seneca Enterprise Ltd. Part of Seneca Radio Planner; see LICENSE.
"""Synthetic industrial estate for tests and the example: 2 m DTM/DSM GeoTIFFs in
EPSG:27700, building footprints, a site boundary and an n77 project.

Layout (metres from the south-west corner, 1200 x 900 m):
  ground   20 m rising 6 m to the east, a 25 m hill centred (1050, 150)
  B1-B3    warehouses 14 m high; OFFICE 22 m; UNITS row of 8 m units
  trees    15 m belt along the north edge (y 820-850), copse around (300, 650)
  masts    M1 25 m lattice at (560, 420), 3 sectors; R2 on the office roof
"""
import json
import os
import sys

import numpy as np
import rasterio
from rasterio.transform import from_origin

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(HERE), "examples")
os.makedirs(OUT, exist_ok=True)
E0, N0, RES, W, H = 451000.0, 207000.0, 2.0, 1200, 900   # SW corner, BNG
nx, ny = int(W / RES), int(H / RES)
xs = (np.arange(nx) + 0.5) * RES
ys = H - (np.arange(ny) + 0.5) * RES                      # local y (north up)
X, Y = np.meshgrid(xs, ys)

dtm = 20 + 6 * X / W + 25 * np.exp(-((X - 1050) ** 2 + (Y - 150) ** 2) / (2 * 90 ** 2))
clutter = np.zeros_like(dtm)
buildings = {  # name: (x0, y0, x1, y1, height)
    "B1": (150, 250, 270, 310, 14), "B2": (150, 360, 270, 420, 14), "B3": (700, 250, 760, 370, 14),
    "OFFICE": (420, 560, 460, 585, 22),
    "U1": (800, 520, 830, 540, 8), "U2": (835, 520, 865, 540, 8), "U3": (870, 520, 900, 540, 8),
}
feats = []
for name, (x0, y0, x1, y1, h) in buildings.items():
    m = (X >= x0) & (X < x1) & (Y >= y0) & (Y < y1)
    clutter[m] = h
    ring = [[E0 + x0, N0 + y0], [E0 + x1, N0 + y0], [E0 + x1, N0 + y1], [E0 + x0, N0 + y1], [E0 + x0, N0 + y0]]
    feats.append({"type": "Feature", "properties": {"name": name, "height_m": h},
                  "geometry": {"type": "Polygon", "coordinates": [ring]}})
trees = ((Y >= 820) & (Y < 850)) | (np.hypot(X - 300, Y - 650) < 35)
clutter[trees] = np.maximum(clutter[trees], 15)
dsm = dtm + clutter

prof = dict(driver="GTiff", height=ny, width=nx, count=1, dtype="float32", crs="EPSG:27700",
            transform=from_origin(E0, N0 + H, RES, RES), nodata=-9999)
for name, arr in (("dtm", dtm), ("dsm", dsm)):
    with rasterio.open(os.path.join(OUT, f"{name}.tif"), "w", **prof) as d:
        d.write(arr.astype("float32"), 1)
crs = {"type": "name", "properties": {"name": "EPSG:27700"}}
json.dump({"type": "FeatureCollection", "crs": crs, "features": feats},
          open(os.path.join(OUT, "buildings.geojson"), "w"), indent=1)
bound = [[E0 + 60, N0 + 60], [E0 + 1000, N0 + 60], [E0 + 1000, N0 + 800], [E0 + 60, N0 + 800], [E0 + 60, N0 + 60]]
json.dump({"type": "FeatureCollection", "crs": crs, "features": [
    {"type": "Feature", "properties": {"name": "site boundary"}, "geometry": {"type": "Polygon", "coordinates": [bound]}}]},
    open(os.path.join(OUT, "site_boundary.geojson"), "w"), indent=1)

sector = lambda n, az, tilt: {"name": n, "azimuth_deg": az, "tilt_deg": tilt, "tx_power_dbm": 37, "gain_dbi": 17,
                              "hpbw_h_deg": 65, "hpbw_v_deg": 7, "channel": "n77-3900", "bandwidth_mhz": 100}
project = {
    "name": "Test estate - private 5G n77",
    "dtm": "dtm.tif", "dsm": "dsm.tif", "buildings": "buildings.geojson", "area": "site_boundary.geojson",
    "frequency_ghz": 3.9, "o2i_model": "low",
    "thresholds": {"rsrp": -105, "sinr": 0, "ul_snr": 0},
    "sites": [
        {"name": "M1", "x": E0 + 560, "y": N0 + 420, "height_m": 25, "scenario": "UMa",
         "sectors": [sector("M1-A", 0, 4), sector("M1-B", 120, 4), sector("M1-C", 240, 4)]},
        {"name": "R2", "x": E0 + 440, "y": N0 + 572, "height_m": 26, "scenario": "UMa",
         "sectors": [sector("R2-A", 300, 6)]},
    ],
    "output": "out_n77",
}
json.dump(project, open(os.path.join(OUT, "project_n77.json"), "w"), indent=1)
print("test site written to", OUT)
