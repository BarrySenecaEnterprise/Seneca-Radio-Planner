---
name: outdoor-rf-planner
description: Predicts outdoor and outdoor-to-indoor coverage for private 5G (NR) and LTE masts from LIDAR height data, with terrain, buildings and trees. It can download Environment Agency 1 m LIDAR for a postcode or grid reference in England, traces what blocks each path, applies 3GPP TR 38.901 path loss with ITU-R P.526 diffraction, and produces RSRP, SINR and uplink maps as PNGs and styled GeoTIFFs for QGIS, path profiles, coverage statistics and a draft report. Use it when someone wants outdoor radio or mast coverage, a private 5G or LTE site plan, a terrain or clutter path check, an antenna height or power comparison, or a coverage map around a postcode. Not for Wi-Fi or for coverage inside a floor plan; use indoor-rf-planner for those.
license: AGPL-3.0-or-later. Complete terms in LICENSE
---

# Outdoor RF planner

Turns height data and a list of masts into coverage maps for LTE and private 5G. The scripts do the
maths. Your job is the judgement: agree the inputs, look at every picture, and write up the results
honestly.

**Folders:**
- `SKILL` means this skill's folder. Commands are `python "$SKILL/scripts/planner.py" <command>`.
- Work in a separate **work folder** for each site. Never put project files or outputs in the skill folder.
- Paths in `project.json` are relative to the project file.

## Rules (always follow)

1. **Uncalibrated results are drafts.** Without a `calibration` from a real drive or walk survey, the code
   takes off a 90%-confidence margin (7.7–10.4 dB) and watermarks the maps.
   - Never remove the margin, lower `uncalibrated_sigma_floor_db`, or invent a `calibration`.
   - The first lines of every report say it is an uncalibrated estimate that needs a survey.
2. **Don't claim an accuracy figure.** State the margin and the assumptions instead.
3. **Use only numbers from `summary.json` or the command output.** Never read coverage off a map by eye.
4. **Agree power, mast position and target with the user before relying on a result.** If you assumed
   something, say so in the answer and in the report.
5. **Ask before downloading.** `fetch` downloads about 13 MB for each square kilometre. Tell the user the
   source, the area and the size, and get their yes, unless they already asked for that data.
6. **Site locations can be confidential.** Only send a postcode or the download area to the services
   `fetch` uses. Don't put customer names or sites into web searches.

## Setup
```
python "$SKILL/scripts/planner.py" doctor
```
If it says NOT READY: `pip install -r "$SKILL/requirements.txt"`.

## Workflow

| Step | Ends when |
|---|---|
| 1. Collect the brief | You know what must be covered, and with what |
| 2. Agree where the mast can go | **The user says yes** to the position and height |
| 3. Get the height data | The layers are checked against what is really there |
| 4. Set the target and power | **The user says yes**, and the spectrum question is raised |
| 5. Run and check | Every map and at least two profiles make sense |
| 6. Test the assumptions | You know what changes the answer |
| 7. Report | Draft with limits and open questions |

### 1. Collect the brief
Ask only for what is missing:
- **Where:** postcode, grid reference or lat/lon, and the site boundary if there is one.
- **What:** LTE or private 5G, frequency, channel width, number of masts and sectors.
- **Who uses it:** phones, vehicles, fixed units; outdoors only or inside buildings too.

### 2. Agree where the mast can go
- **Position:** is the land or building available? A postcode centre is only a starting point, and is often
  on someone's house. Say so.
- **Height above ground**, and whether it is a new mast, a roof or an existing structure.
- **Practicalities:** power, backhaul, access, planning permission, landlord, nearby airfields.

### 3. Get the height data
**In England:**
```
python "$SKILL/scripts/planner.py" fetch --postcode "AB1 2CD" --size 4000 --out work/
python "$SKILL/scripts/planner.py" fetch --xy 337766 375201 --size 4000 --out work/
```
- `--size` is the side of the square in metres, centred on the point. Allow at least twice the expected
  range. Low-power masts (about 1 W) rarely need more than 4000.
- It writes `dtm.tif` (ground), `dsm.tif` (first return: roofs and tree tops), `dsm_last.tif` and
  `buildings.geojson`.
- **Building outlines are estimated** from the LIDAR: roofs are smooth and solid, trees are not. The area
  can be wrong for greenhouses, dense hedges, very small roofs and anything built since the survey. Use OS
  or OpenStreetMap footprints if the user has them.
- The service limits how fast it can be used. The command waits when asked and skips layers it already has,
  so just run it again if it stops.
- The postcode goes to postcodes.io to find its position. Use `--xy` to avoid that.
- Credit the data in the report: "Contains Environment Agency information © Environment Agency and database
  right. Open Government Licence v3.0."

**Elsewhere,** or with no network: ask the user for a ground (DTM) and surface (DSM) GeoTIFF on the same
grid, and building footprints as GeoJSON. Wales and Scotland publish their own LIDAR. Without footprints
every tree counts as a solid building, and there are no indoor results.

**Check it:** the first map's background is the surface data. Make sure that streets, buildings and the mast
position are where they should be, and that the building percentage is sensible (roughly 8–20% for suburbs).

### 4. Set the target and power
Propose these and get a yes:
- **Signal (RSRP):** −105 dBm for coverage, −95 dBm for good. SINR and uplink SNR: 0 dB or more.
- **Power:** ask whether the figure is **EIRP** (radiated) or **transmitter power** (fed into the antenna).
  - EIRP = `tx_power_dbm` + `gain_dbi` − `cable_loss_db`. 1 W is 30 dBm.
  - For a stated EIRP, set `tx_power_dbm` to it and `gain_dbi` to 0.
  - If nobody knows, run both and show the difference.
- **Antenna:** for an omni set `hpbw_h_deg` to `"omni"`. A typical 8 dBi omni has `hpbw_v_deg` of about 10.
- **High gain at a fixed EIRP doesn't add range.** It narrows the beam, so ground near the mast can be missed.
  Compare antennas and tilts before recommending one.
- **Receiver:** phones are about 0 dBi. For a vehicle or fixed antenna, set `ue_gain_dbi`.
- **Channel width matters:** the same power over 20 MHz gives 6 dB less RSRP than over 5 MHz.
- **`scenario`:** what surrounds the mast. Say which you used in the report.
  - `SMa`: suburbs and villages, where most roofs are houses (about 10 m or lower) and the mast is above them.
    The planner measures the typical roof height from the LIDAR and prints it.
  - `UMa`: built-up town or city, or an industrial estate with taller buildings. The default, and the more
    cautious choice. If you're unsure, run both and show the difference.
  - `UMi`: street-level cells of about 10 m, below the roofs.
  - `RMa`: open country.
- **Spectrum:** tell the user if the band needs a licence they may not have. In the UK the 2100 MHz band is
  licensed to the mobile operators, and private networks usually use an Ofcom Shared Access licence, often
  in 3.8–4.2 GHz. Check Ofcom's current rules.

### 5. Run and check
Start from `assets/project_template.json`; every key is in `references/project-schema.md`.
```
python "$SKILL/scripts/planner.py" run project.json
python "$SKILL/scripts/planner.py" profile project.json --sector M1-A --to 338100 375600
```
- **Open every PNG:** `rsrp`, `sinr`, `ul_snr`, `state`. Shadows should sit behind hills, buildings and
  trees as seen from the mast.
- **Run `profile` on at least two points:** one covered and one not. The drawn path should explain the result.
- **`coverage_by_distance` in `summary.json`** gives the share of outdoor area covered in rings around the
  nearest mast. It is the fairest way to answer "how far does it reach?" The overall percentage depends on
  how big an area you assessed, so never quote it without the area.
- **All targets:** `pct_area_all_targets_ok` counts places where RSRP, SINR and uplink all meet target. The weakest is the limit.
- **SINR allowance:** SINR includes a fixed 3 dB interference allowance (`interference_allowance_db`) for other
  operators' masts that aren't modelled. Say so in the report. Lower it or set 0 only with a reason (e.g. an isolated rural site).
- **Warnings to act on:** "beyond max_range_m" means part of the assessed area is counted as not covered; raise the
  range or shrink the area. "No LIDAR data" means heights were filled in; check `lidar_missing.tif` and say which
  areas are affected in the report.
- **Speed:** use `resolution_m` 2–4 and `max_range_m` no bigger than you need. At 2 m, allow
  about 165 s per mast for a 2 km range; doubling the range takes about eight times as long. Re-runs that only
  change power, gain, tilt or bandwidth take seconds.

### 6. Test the assumptions
Copy the project with a different `"output"` folder and change one thing at a time. The most useful:
- antenna height, and EIRP or transmitter power;
- `o2i_model` `high` for modern buildings with coated glass, if indoor coverage matters;
- a move of 20–50 m, if the position isn't fixed;
- winter: trees are modelled in leaf, so bare trees are better than predicted.

### 7. Report
Use `references/report-template.md`, with every number from `summary.json`. Include the draft status and
margin, the mast table, reach by distance, the maps, what was assumed, the limits in
`references/method.md` that matter here, the data credit, and next steps.

The `.tif` files open in QGIS already styled. Tell the user which folder they are in.

## When the user has survey data
There is no calibrate command for outdoor plans yet. If measurements exist, compare them with the maps and
report the differences, but don't write a `calibration` entry without at least 20 well-spread points and the
user's agreement on how σ and bias were worked out.

## Troubleshooting
- **"outside the terrain rasters":** the mast isn't inside the data. Check the coordinate system.
- **"must be on the same grid":** align the DTM and DSM first (QGIS: Align rasters).
- **`fetch failed`:** check the place is in England, then try again later. In the Claude web app the network
  may be blocked: ask the user to download the tiles from the Environment Agency and upload them.
- **Self-test:** `python "$SKILL/scripts/tests/test_outdoor.py"` should report all checks passing (about 2 minutes;
  it includes a 14-step ladder of made-up LIDAR scenes checked against hand sums, in `tests/test_ladder.py`).
