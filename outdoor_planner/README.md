# Outdoor private 5G / LTE planner (v1)

Predicts outdoor and outdoor-to-indoor coverage for private 5G (NR) and LTE from LIDAR surface
models. The outputs are GeoTIFFs that open in QGIS already styled, plus PNG previews and a
`summary.json`. Uncalibrated results carry a 90%-confidence pessimistic margin and are marked as
drafts, as in the indoor planner.

## Commands
```
python planner.py doctor
python planner.py fetch   --postcode "AB1 2CD" --size 4000 --out site/   # EA 1 m LIDAR, England
python planner.py run     project.json
python planner.py profile project.json --sector M1-A --to 451760 207200
python tests/make_test_site.py      # rebuild the synthetic example in examples/
python tests/test_outdoor.py        # self-checks, including the 14-step test ladder (tests/test_ladder.py)
python build_skill.py --install     # build the Claude Skill and install it
```

## Inputs
| Input | Use | UK source |
|---|---|---|
| DTM GeoTIFF | Bare-earth ground height | Environment Agency National LIDAR Programme / LIDAR Composite DTM, 1 m (Open Government Licence) |
| DSM GeoTIFF | First-return surface: ground, buildings and trees | EA LIDAR Composite **First Return** DSM, 1 m |
| Building footprints (GeoJSON) | Separate buildings from trees; mark indoor pixels | OS OpenMap Local or OS MasterMap buildings, or OpenStreetMap |
| Site boundary (GeoJSON) | Area used for the statistics | Customer drawing, or draw it in QGIS |

- **Grid:** the DTM and DSM must be on the same grid (QGIS *Align rasters* does this).
- **Coordinates:** the rasters' CRS (EPSG:27700 BNG), or `lat`/`lon` per site.
- **GeoJSON:** can be lon/lat or BNG.

## Method
- **What blocks each path:**
  - For each site, rays are cast every ~0.04°. Every receiver point on a ray is tested against every
    surface sample before it, with 4/3-earth curvature included.
  - That gives, per path: blocked by terrain, blocked by a building, metres of tree canopy crossed,
    the number of separate obstacles, and the diffraction loss. Ground that dips and reappears
    within 10 m counts as the same hill.
  - The receiver's own building is ignored for indoor points; its walls are the O2I loss.
  - The ray method was checked against brute-force line sampling and agrees on 99.5% of pixels.
- **Path loss:** 3GPP TR 38.901 UMa / UMi / RMa, using the LOS formula for clear paths and the
  NLOS formula for blocked ones.
  - Clear paths that graze an obstacle get a partial diffraction loss.
  - Paths behind buildings or hills get a three-edge (Deygout) diffraction loss built from ITU-R P.526
    knife edges: the worst edge on the path, plus the worst edge on each side of it, such as the next
    house or the near side of a wide roof. So the signal drops behind a house and recovers over open
    ground. The side edges are faded in as the main edge starts to matter; that taper is our own.
  - Behind buildings the NLOS value is the **most** loss applied, so these results are never more
    pessimistic than 38.901 NLOS and are often less. The deepest shadow right behind a house is
    therefore not shown.
  - Behind hills there is no such limit, because 38.901 NLOS describes streets, not terrain.
  - Trees add Weissberger foliage loss for the metres of canopy on the path, whether or not a building
    or hill is in the way too. On a blocked path the leaves are counted along the way over the worst
    obstacle, not along the straight line through it. The total is capped at NLOS, except behind hills.
  - Indoor points get 38.901 O2I loss (low- or high-loss building).
- **Antennas:** 38.901 sector pattern with peak gain, horizontal and vertical beamwidth, downtilt
  and front-to-back ratio, or omni.
- **Metrics:**
  - **RSRP:** the serving cell is chosen on RSRP.
  - **Downlink SINR:** every co-channel cell interferes at full load.
  - **Uplink SNR:** a UE at 23 dBm over `ul_prb` resource blocks.
  - **Shared cells:** sectors with the same `cell` id act as one cell (multi-RU / DAS).
- **Margin:**
  - The wanted signal is reduced by 1.2816 × σ, where σ is the 38.901 shadow-fading σ of the serving
    path (LOS 4, NLOS 6–8 dB). Indoors, σ is combined with the O2I σ.
  - σ is floored at 6 dB, giving 7.7–10.4 dB.
  - A `calibration` from a survey replaces σ. A model-high bias is added; a model-low bias is not
    credited.

## Outputs (`output` folder)
| File | Content |
|---|---|
| `rsrp_dbm.tif`, `sinr_db.tif`, `ul_snr_db.tif` | Coverage after the margin. Six classes around the target, red below it and green at or above it |
| `best_cell.tif` | Serving cell |
| `path_state.tif` | LOS / LOS through trees / NLOS building / NLOS terrain |
| `margin_db.tif` | The margin applied at each pixel |
| `sectors.geojson` | Sector points with their settings |
| `*.png` | Previews over a hillshade, watermarked while uncalibrated |
| `summary.json` | % of area meeting each target, overall and split outdoor/indoor; percentiles; path-state mix; area per cell |

Each `.tif` has a matching `.qml`, which QGIS applies automatically when the layer is added. This
was checked in QGIS 3.34.

## Limits (v1)
- **Speed:** a suburban site at 2 m resolution takes about 20 s for a 1 km range and 165 s for 2 km, per mast.
  Doubling the range takes about eight times as long, and so does halving the pixel size. Traced paths are kept in the temp folder, so changing power, gain, tilt or
  bandwidth takes seconds.
- **Validity:** 38.901 is statistical and valid to about 5 km (UMa/UMi) or 10 km (RMa). The
  planner warns when the area goes beyond that.
- **Diffraction:** behind one building, or in open ground behind several, the loss is usually below 38.901 NLOS. That is physical for
  an isolated warehouse, but it has not been checked against measurements.
- **First-return DSM** shows trees in leaf as solid canopy. Foliage loss assumes in-leaf
  conditions, which is pessimistic in winter.
- **Not modelled:** reflections (for example off warehouse walls), metal clutter such as
  containers and cranes unless the LIDAR captured it, and antenna patterns beyond the 38.901
  parametric pattern (no vendor pattern files yet).
- **Running inside QGIS:** v1 runs outside QGIS, using rasterio, and QGIS loads the results. A
  Processing-toolbox wrapper is the next step.
