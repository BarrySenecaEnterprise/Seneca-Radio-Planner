# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Seneca Enterprise Ltd. Part of Seneca Radio Planner; see LICENSE.
"""Raster / vector input and output: GeoTIFF via rasterio, GeoJSON, QGIS .qml styles."""
from __future__ import annotations

import json
import os

import numpy as np
import rasterio
from rasterio.features import rasterize
from rasterio.transform import from_origin

from terrain import Grid


def _block(arr, f, how):
    ny, nx = (arr.shape[0] // f) * f, (arr.shape[1] // f) * f
    a = arr[:ny, :nx].reshape(ny // f, f, nx // f, f)
    return {"max": a.max(axis=(1, 3)), "mean": a.mean(axis=(1, 3)), "any": a.any(axis=(1, 3))}[how]


def load_geojson(path, dst_crs):
    """Polygons from a GeoJSON file, reprojected to dst_crs if the file is lon/lat."""
    with open(path, encoding="utf-8") as fh:
        gj = json.load(fh)
    feats = gj["features"] if gj.get("type") == "FeatureCollection" else [gj]
    geoms = [f["geometry"] if "geometry" in f else f for f in feats]
    src = (gj.get("crs") or {}).get("properties", {}).get("name")
    lonlat = src is None or "4326" in str(src) or "CRS84" in str(src)
    if lonlat and _looks_projected(geoms):
        lonlat = False                            # unlabelled but clearly metres: assume raster CRS
    if lonlat and dst_crs is not None:
        from rasterio.warp import transform_geom
        geoms = [transform_geom("EPSG:4326", dst_crs, g) for g in geoms]
    elif src and dst_crs is not None and not lonlat:
        from rasterio.warp import transform_geom
        geoms = [transform_geom(src, dst_crs, g) for g in geoms]
    return geoms


def _looks_projected(geoms):
    def first(c):
        while isinstance(c, (list, tuple)) and c and isinstance(c[0], (list, tuple)):
            c = c[0]
        return c
    for g in geoms:
        c = first(g.get("coordinates", []))
        if c and (abs(c[0]) > 180 or abs(c[1]) > 90):
            return True
    return False


def load_grid(dtm_path, dsm_path, buildings_path=None, resolution_m=None):
    with rasterio.open(dtm_path) as a, rasterio.open(dsm_path) as b:
        if a.transform != b.transform or a.shape != b.shape:
            raise ValueError("DTM and DSM must be on the same grid (same extent and resolution); "
                             "align them first, e.g. with QGIS 'Align rasters'")
        t = a.transform
        if abs(t.b) > 1e-9 or abs(t.d) > 1e-9 or abs(abs(t.a) - abs(t.e)) > 1e-6:
            raise ValueError("rasters must be north-up with square pixels")
        if a.crs != b.crs:
            raise ValueError(f"DTM and DSM are in different coordinate systems ({a.crs} and {b.crs}); "
                             "reproject one to match the other")
        if a.crs is not None and a.crs.is_geographic:
            raise ValueError(f"rasters are in degrees ({a.crs}); reproject them to a metre grid such as "
                             "British National Grid (EPSG:27700)")
        if a.crs is not None and str(a.crs.linear_units).lower() not in ("metre", "meter", "metres", "meters", "m"):
            raise ValueError(f"raster units are {a.crs.linear_units}, not metres; reproject to a metre grid")
        if not (t.a > 0 and t.e < 0):
            raise ValueError("rasters must be north-up (first row at the north edge, x increasing east)")
        dtm = a.read(1, masked=True).astype(float).filled(np.nan)
        dsm = b.read(1, masked=True).astype(float).filled(np.nan)
        crs = a.crs.to_string() if a.crs else None
        res = t.a
        x0, y0 = t.c, t.f
    # holes in LIDAR (water, no return): ground = surface, no clutter. Remembered so runs can warn
    missing = np.isnan(dtm) | np.isnan(dsm)
    dtm = np.where(np.isnan(dtm), dsm, dtm)
    dsm = np.where(np.isnan(dsm), dtm, dsm)
    if np.isnan(dtm).all():
        raise ValueError("terrain rasters contain no data")
    dtm = np.where(np.isnan(dtm), np.nanmin(dtm), dtm); dsm = np.where(np.isnan(dsm), dtm, dsm)
    if buildings_path:
        geoms = load_geojson(buildings_path, crs)
        bld = rasterize(((g, 1) for g in geoms), out_shape=dtm.shape, transform=from_origin(x0, y0, res, res),
                        fill=0, all_touched=False, dtype="uint8").astype(bool)
        has_fp = True
    else:
        bld = np.zeros(dtm.shape, bool)
        has_fp = False
    if resolution_m and resolution_m > res * 1.01:
        f = int(round(resolution_m / res))
        if abs(f * res - resolution_m) > 1e-6:
            raise ValueError(f"resolution_m must be a whole multiple of the raster's {res} m")
        dtm, dsm, bld = _block(dtm, f, "mean"), _block(dsm, f, "max"), _block(bld, f, "any")
        missing = _block(missing, f, "any")
        res = res * f
    grid = Grid(dtm, dsm, bld, x0, y0, res, crs, has_fp)
    grid.missing = missing                        # True where the LIDAR had no data and heights were filled in
    return grid


def area_mask(grid, area_path):
    if not area_path:
        return np.ones(grid.shape, bool)
    geoms = load_geojson(area_path, grid.crs)
    return rasterize(((g, 1) for g in geoms), out_shape=grid.shape,
                     transform=from_origin(grid.x0, grid.y0, grid.res, grid.res), fill=0, dtype="uint8").astype(bool)


def write_tif(path, arr, grid, nodata=None, dtype="float32"):
    profile = dict(driver="GTiff", height=arr.shape[0], width=arr.shape[1], count=1, dtype=dtype,
                   crs=grid.crs, transform=from_origin(grid.x0, grid.y0, grid.res, grid.res),
                   compress="deflate", nodata=nodata)
    data = arr.astype(dtype)
    if dtype.startswith("float"):
        data = np.where(np.isfinite(data), data, np.nan).astype(dtype)
        profile["nodata"] = np.nan
    with rasterio.open(path, "w", **profile) as dst:
        dst.write(data, 1)


# ------------------------------------------------------------------ QGIS styles
_HEAD = "<!DOCTYPE qgis PUBLIC 'http://mrcc.com/qgis.dtd' 'SYSTEM'>\n<qgis version=\"3.34\" styleCategories=\"Symbology\">\n <pipe>\n"
_TAIL = " </pipe>\n</qgis>\n"


def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def qml_classes(path, breaks, colours, labels, opacity=0.75):
    """Discrete pseudocolour: class i covers values <= breaks[i] (last = inf)."""
    items = "\n".join(f'      <item alpha="255" value="{b}" label="{_esc(l)}" color="{c}"/>'
                      for b, c, l in zip(breaks, colours, labels))
    lo = breaks[0] - 10
    hi = breaks[-2] + 10 if len(breaks) > 1 else breaks[0] + 10
    body = (f'  <rasterrenderer type="singlebandpseudocolor" band="1" opacity="{opacity}" alphaBand="-1" '
            f'classificationMin="{lo}" classificationMax="{hi}">\n   <rastershader>\n'
            f'    <colorrampshader colorRampType="DISCRETE" classificationMode="1" clip="0" '
            f'minimumValue="{lo}" maximumValue="{hi}">\n{items}\n    </colorrampshader>\n   </rastershader>\n'
            f'  </rasterrenderer>\n')
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(_HEAD + body + _TAIL)


def qml_palette(path, entries, opacity=0.75):
    """Paletted (categorical): entries = [(value, colour, label)]."""
    pal = "\n".join(f'    <paletteEntry value="{v}" color="{c}" label="{_esc(l)}" alpha="255"/>' for v, c, l in entries)
    body = (f'  <rasterrenderer type="paletted" band="1" opacity="{opacity}" alphaBand="-1">\n'
            f'   <colorPalette>\n{pal}\n   </colorPalette>\n  </rasterrenderer>\n')
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(_HEAD + body + _TAIL)


def threshold_classes(thr, step, unit="dBm"):
    """Six classes around a target: three below it (reds), three at/above it (greens)."""
    e = [thr - 2 * step, thr - step, thr, thr + step, thr + 2 * step]
    eps = 1e-6                     # DISCRETE classes are "<= break": keep the target itself green
    breaks = [e[0] - eps, e[1] - eps, e[2] - eps, e[3] - eps, e[4] - eps, "inf"]
    colours = ["#7b0000", "#d7191c", "#fdae61", "#a6d96a", "#52b151", "#1a7837"]
    labels = [f"< {e[0]:g} {unit}", f"{e[0]:g} to {e[1]:g}", f"{e[1]:g} to {e[2]:g} (below target)",
              f"{e[2]:g} to {e[3]:g} (meets target)", f"{e[3]:g} to {e[4]:g}", f">= {e[4]:g} {unit}"]
    return breaks, colours, labels
