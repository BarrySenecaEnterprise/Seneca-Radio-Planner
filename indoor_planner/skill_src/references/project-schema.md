# project.json reference

Paths are relative to the project file. Coordinates are metres from the **top-left** corner of the
PDF page as displayed, with x to the right and y downwards.

| Key | Required | Default | Meaning |
|---|---|---|---|
| `name` | | file name | Shown in titles and the summary |
| `pdf` | yes | | Vector PDF floor plan |
| `page` | | 0 | Page index (0 = first page) |
| `scale` | yes* | | Drawing scale 1:N at the printed paper size (100 for 1:100) |
| `m_per_pt` | yes* | | Metres per PDF point, instead of `scale` (= 0.0254/72 × N) |
| `frequency_ghz` | yes | | Carrier, 0.1–100 GHz. One frequency per project |
| `styles` | yes | | `{style key from inspect: assembly}`. Unlisted styles are ignored |
| `radios` | yes for run/search | | List of radios, see below |
| `mounting` | before placing radios | | Where equipment may go, see below. Without it, `run` and `search` warn that nothing has been agreed |
| `thresholds` | | `best_dbm` −67, `rsrp` −105 | Target used for coverage % and the contour |
| `grid_m` | | 0.25 | Prediction resolution. Use 0.5 while iterating |
| `path_loss_exponent` | | 2.0 | n in 10·n·log10(d) |
| `rx_height_m` | | 1.0 | Height of the device above the floor: about 1 m for a phone or laptop, more for a scanner on a forklift. Ask, don't assume |
| `rx_gain_dbi` | | 0 | The device's antenna gain, from its datasheet. Added to everything it receives, signal and interference alike. Can be negative. For `calibrate`, use the survey device's gain |
| `doors` | | "closed" | `"closed"` puts a door in every doorway: at each door swing on the drawing, and in wall gaps 0.65–1.25 m wide. `"open"` gives every doorway no loss; use it only when the user asks |
| `door_material` | | `office_door` | What closed doors are made of, for the whole floor |
| `open_door_regions` | | | Polygons; a door whose middle is inside one stays open |
| `diffraction` | | false | `true` lets signal bend round wall ends and corners. The template turns it on; projects without the key keep their old results. `search` leaves it out to stay quick, so its figures are slightly low |
| `ceiling_height_m` | | 2.4 | Room height. Sets the default radio height and the "above the ceiling" warning. Give the real height for warehouses and halls |
| `noise_figure_db` | | 7.0 | Receiver noise figure for SNR/SINR |
| `max_incidence_deg` | | 80 | Wall-loss angle cap |
| `uncalibrated_sigma_db` | | 6.0 | Assumed model spread. Margin = 1.2816 × σ. **Do not lower it without evidence** |
| `calibration` | | none | `{"sigma_db", "bias_db", "survey", "points"}` from `planner.py calibrate`, **real survey only** |
| `area_polygon` | | traced from walls | `[[x, y], ...]` floor area to assess |
| `exclude_polygons` | | [] | List of polygons to leave out: atria, risers, plant |
| `pair_double_lines` | | true | Merge two-line walls into one. Turn off only for single-line drawings |
| `close_junctions` | | true | Extend wall ends across gaps of 0.35 m or less to meet the wall they run into (corners, T-junctions) |
| `extra_walls` | | [] | Walls to add: `[{"x1", "y1", "x2", "y2", "assembly", "thickness"?, "height"?}]`, in m. `height` is for racking and screens: signal above it passes freely. Without it the wall is floor to ceiling |
| `material_regions` | | [] | `[{"polygon", "assembly", "from"?}]`. Walls whose midpoint falls inside take this material; with `from`, only walls of that material. For drawings where one style covers several materials, e.g. outside glazing and glass partitions |
| `remove_wall_regions` | | [] | Polygons. Extracted walls whose midpoint falls inside are dropped |
| `pdf_backend` | | automatic | `"pymupdf"` or `"pdfplumber"`. Pin it if inspect and run disagree |
| `output` | | `output` | Output folder for images, `summary.json` and the CSVs |

\* Give either `scale` or `m_per_pt`.

## Mounting areas
```json
"mounting": {
  "status": "assumed",
  "confirmed_by": "",
  "zones": [{"name": "Open plan ceiling", "polygon": [[6, 6], [16, 6], [16, 22], [6, 22]], "z": 2.6}],
  "no_go": [{"name": "Director's office", "polygon": [[6, 6], [12, 6], [12, 10], [6, 10]]}],
  "notes": "Cables to comms room on the north wall. No work above the robots."
}
```
| Key | Notes |
|---|---|
| `status` | `assumed`, or `confirmed` once the user or customer has agreed the marked-up plan |
| `confirmed_by` | Who and when. Needed for `confirmed` |
| `zones` | Where equipment is allowed. With none listed, anywhere outside the no-go areas is allowed |
| `zones[].z` | Agreed mounting height above the floor, m. `search` uses it, and it is the default height for radios there. `run` warns if a radio is more than 0.25 m from it |
| `no_go` | Where nothing may go. These win where they overlap a zone |
| `notes` | Clearances, access, cabling, head-end and permissions. Not checked by the code |

## Radio entries
```json
{"name": "AP1", "x": 8, "y": 15, "eirp_dbm": 20, "channel": "36",
 "tech": "wifi", "bandwidth_mhz": 20, "z": 2.3}
```
| Key | Default | Notes |
|---|---|---|
| `name` | | Unique |
| `x`, `y` | | Metres from the top-left |
| `eirp_dbm` | | Total EIRP across the channel, including antenna gain |
| `channel` | | Free text. Radios with **identical** strings interfere; anything else doesn't |
| `tech` | `wifi` | `wifi`, `nr` or `lte` |
| `bandwidth_mhz` | 20 | Wi-Fi 20/40/80/160/320; NR per TS 38.101-1 (30 kHz: 5–100); LTE 1.4/3/5/10/15/20 |
| `scs_khz` | 30 | NR subcarrier spacing, 15 or 30 |
| `z` | zone's `z`, or ceiling − 0.1 | Antenna height above the floor, m (2.3 with the default ceiling) |
| `cell` | radio name | Shared-cell id. Radios with the same id are **one cell** (multi-RU / DAS): power adds and there's no interference between them. They must share the channel, width and SCS |

## Outputs
- **`mounting.png`:** from `mounting`: allowed areas in green, no-go areas in red, with names and heights.
- **`walls.png`:** extracted walls by material, the assessed area and the radios.
- **`best_dbm.png`, `sinr.png`, `rsrp.png`:** the heatmaps (`rsrp` for cellular only). With
  several technologies in one project the names get a `<tech>_` prefix.
- **`summary.json`:**
  - status (DRAFT or calibrated) and the margin;
  - `mounting`: status, who confirmed it, the area names, and `problems` (radios in the wrong place);
  - `doors`: closed or open, how many, and how each was found;
  - `rx_height_m`, `rx_gain_dbi`, `diffraction`, and `device_assumed` (device settings nobody gave);
  - the wall table and the radios;
  - per layer:
    - % of area at or above the threshold;
    - metric min/P10/median/P90;
    - SINR min/P10/median;
    - % of area with SINR ≥ 0/10/20 dB;
    - % of area served by each cell (`pct_area_served_by_cell`).
  - Wall table, per assembly: `loss_db_used` [min, max] as modelled at the drawn thickness,
    `loss_db_library_nominal`, and `drawn_thickness_mm`.
- **`search_<radio>.png`:** from `search`.
- **`calibration_points.csv`:** from `calibrate`.
