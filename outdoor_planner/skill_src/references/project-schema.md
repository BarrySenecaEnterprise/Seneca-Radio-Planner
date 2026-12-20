# project.json reference

Coordinates are in the height data's coordinate system: British National Grid (EPSG:27700) for `fetch` data.

| Key | Required | Default | Meaning |
|---|---|---|---|
| `name` | | file name | Shown on the maps |
| `dtm`, `dsm` | yes | | Ground and first-return surface GeoTIFFs, on the same grid |
| `buildings` | | none | Footprints, GeoJSON. Without them all clutter counts as building, with no indoor results |
| `area` | | whole map | Boundary for the statistics, GeoJSON |
| `frequency_ghz` | yes | | 0.5–100 |
| `resolution_m` | | raster's own | Whole multiple of the raster's pixel size |
| `max_range_m` | | whole map | Furthest distance from a mast to predict. Assessed area beyond it counts as **not covered** |
| `ue_height_m` | | 1.5 | Receiver height above ground |
| `o2i_model` | | `low` | Loss into buildings: `low` (older), `high` (modern coated glass) or `none` |
| `o2i_depth_m` | | 5 | How far inside the building |
| `thresholds` | | −105 / 0 / 0 | `{"rsrp", "sinr", "ul_snr"}` |
| `ue_gain_dbi` | | 0 | Device antenna gain. Raises signal and interference alike; its direction isn't modelled |
| `ue_eirp_dbm`, `ul_prb` | | 23 + `ue_gain_dbi`, 10 | Device radiated power, and uplink resource blocks used |
| `ue_noise_figure_db`, `gnb_noise_figure_db` | | 7, 5 | Noise figures |
| `interference_allowance_db` | | 3 | Fixed rise in downlink noise for other operators' masts that aren't in the plan. Lowers SINR only (by up to this much); RSRP is unchanged. 0 = noise only. Your own co-channel masts are always modelled on top |
| `clutter_height_m` | | 2 | Anything lower than this above ground is ignored |
| `uncalibrated_sigma_floor_db` | | 6 | **Do not lower it without evidence** |
| `calibration` | | none | `{"sigma_db", "bias_db", "survey"}`, **real survey only** |
| `sites` | yes | | See below |
| `output` | | `out` | Output folder |

**Site:** `name`, `x` and `y` (or `lat` and `lon`), `height_m` above ground (1–150), `scenario`
(`UMa`, `SMa`, `UMi`, `RMa`), `sectors`. With `SMa` only, `roof_height_m` (5–50) overrides the roof height
measured within 1 km of the mast; it is required if there are no building outlines.

**Sector:**

| Key | Default | Notes |
|---|---|---|
| `name` | | Unique |
| `tx_power_dbm` | | Power into the cable, total over the channel |
| `gain_dbi`, `cable_loss_db` | 0, 0 | EIRP = power + gain − cable loss |
| `azimuth_deg`, `tilt_deg` | 0, 0 | Clockwise from north; downtilt is positive |
| `hpbw_h_deg`, `hpbw_v_deg` | 65, 65 | Beamwidths. `"omni"` for an omni |
| `fbr_db` | 30 | Front-to-back ratio |
| `tech`, `bandwidth_mhz`, `scs_khz` | `nr`, 100, 30 | LTE: 1.4, 3, 5, 10, 15 or 20 MHz |
| `channel` | `1` | Sectors with the same text interfere |
| `cell` | sector name | Same id = one shared cell |

## Outputs
- **`rsrp.png`, `sinr.png`, `ul_snr.png`, `state.png`:** previews.
- **`*.tif` with `*.qml`:** the same layers for QGIS, plus `best_cell` and `margin_db`.
- **`lidar_missing.tif`:** only when the LIDAR had holes in the assessed area; 1 where heights were filled in.
- **`sectors.geojson`:** the masts.
- **`summary.json`:** `areas` (all, outdoor, indoor; each with `pct_not_predicted`), `coverage_by_distance`,
  `pct_area_all_targets_ok` (RSRP, SINR and uplink all met), `interference_allowance_db`, `lidar_missing_pct`,
  `margin_db`, `warnings`, `sectors`. Percentages are of the whole assessed area: unpredicted pixels count as not covered.
