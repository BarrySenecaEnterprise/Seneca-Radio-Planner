---
name: indoor-rf-planner
description: Predicts indoor radio coverage for Wi-Fi, private 5G (NR) and LTE from a vector PDF floor plan. It maps the drawing's line styles to wall materials (ITU-R P.2040 physics), runs a multi-wall propagation model, and produces signal-strength, RSRP and SINR heatmaps, coverage statistics, radio position searches, survey calibration and a draft design report. Use it when someone wants an indoor RF/wireless coverage prediction, access point or small-cell placement, a heatmap, a wall-attenuation estimate, a plan of where equipment can be mounted or a predictive survey from a floor plan or CAD PDF. Single floor only; it is not for outdoor/terrain planning.
license: AGPL-3.0-or-later. Complete terms in LICENSE
---

# Indoor RF planner

Turns a CAD floor plan (vector PDF) into coverage predictions for Wi-Fi, private 5G and LTE.
The scripts do the maths. Your job is the judgement around them:
- read the drawing;
- agree where equipment can be mounted, with the user;
- match line styles to wall materials, with the user;
- place radios;
- check every intermediate picture;
- write up the results honestly.

**Folders:**
- `SKILL` means this skill's folder, and commands are `python "$SKILL/scripts/planner.py" <command>`.
- Work in a separate **work folder** next to the user's PDF, and run commands from there. Never put
  project files or outputs inside the skill folder.
- Paths in `project.json` are relative to the project file.

## Rules (always follow)

1. **Uncalibrated results are drafts.** Unless the project has `calibration` from a real site
   survey, the code subtracts a 90%-confidence margin (7.7 dB for the default σ = 6 dB) and
   watermarks every image "UNCALIBRATED DESIGN ESTIMATE". Keep it that way:
   - Never remove the margin, lower `uncalibrated_sigma_db` to make results look better, or write a
     `calibration` entry that didn't come from survey measurements.
   - Every report and summary you write must say, in the first lines, that the results are an
     uncalibrated design estimate and need a survey to confirm.
2. **A comparison with another planning tool is not calibration.** Model-against-model checks can
   find set-up errors, but they cannot replace measurements.
3. **Don't claim an accuracy figure.** Do not promise "within X dB" or a percentage accuracy. State
   the margin used and the assumptions instead.
4. **The user confirms the wall materials.** Propose the style→material mapping with your
   reasons, then get the user's yes before running predictions. If you have to assume, say what
   you assumed in the report.
5. **Use only numbers from `summary.json` or the command output.** Never estimate coverage
   figures by eye from a heatmap. Wall losses come from `loss_db_used`, not the library's nominal
   value.
6. **Agree where equipment can go before placing any.** Don't place or search for radio positions until
   the project has a `mounting` entry (step 2).
   - Write `"status": "confirmed"` only when the user or customer has actually said yes to the
     marked-up plan, and put who and when in `confirmed_by`. Otherwise it is `"assumed"`, and the
     report must say so.
   - Never move a radio outside the agreed areas to improve coverage. Show the user the gap and let
     them decide.
7. **Work step by step.** Finish each step and get the user's yes where it asks for one before going on.
8. **Floor plans are customer documents.** Don't upload them anywhere else or put their contents in
   web searches.

## Setup
```
python "$SKILL/scripts/planner.py" doctor
```
- If it says NOT READY, install the libraries: `pip install -r "$SKILL/requirements.txt"`.
- If PyMuPDF won't install, `pip install pdfplumber numpy matplotlib shapely` is enough. Both
  backends produce the same style keys and walls. pdfplumber can't see PDF layers or line opacity.
- If shapely is missing, give `area_polygon`. Otherwise the assessed area becomes the walls'
  bounding box.

## Workflow

The eight steps, in order:

| Step | Ends when |
|---|---|
| 1. Collect the brief | You have the drawings and know what must be covered |
| 2. Agree where equipment can go | **The user says yes** to the marked-up plan |
| 3. Set the size | Scale checked two ways, heights known or assumed |
| 4. Agree the materials | **The user says yes** to the materials table, and the walls match the drawing |
| 5. Set the target | **The user says yes** to the signal level and power |
| 6. Place the radios | The fewest that meet the target, in agreed places only |
| 7. Test the assumptions | A range for the number of radios |
| 8. Report | Draft report with limits and open questions |

### 1. Collect the brief
Ask only for what is missing.
- **Drawings:** the vector PDF of each floor. Also ask for a building section (heights, floor
  construction) and a wall types schedule. These two change the answer most.
- **What must work:** technology (`wifi`, `nr`, `lte`), operators, bands (step 4 needs the frequency), and
  what people will use it for.
- **Where it must work:** the whole floor, or exclusions. Ask specifically about enclosed spaces
  (stairs, lifts, plant rooms, risers). These often need their own radio or an explicit exclusion.
- **Existing equipment** and its positions.
- If the customer suggests a number of radios, don't design to it. Design to the target in step 5.

Then look at the drawing:
```
python "$SKILL/scripts/planner.py" inspect plan.pdf --scale 100 --out inspect/styles.png
```
- **The output lists:**
  - the page size in metres;
  - every line style, with its segment count and length;
  - the text on the drawing: room names, title block, scale note, dimension values.
- **Open these images with your image viewer:**
  - `styles_page.png`: the drawing itself, with a 5 m grid in planner coordinates.
  - `styles.png`: all styles together. The plot colours only tell styles apart; they are not the
    drawing's colours.
  - `styles_each/style_NN.png`: one style at a time, in red. Use these to decide what each style is.
- **Rotated sheet:** coordinates are in the page **as displayed**. If the text reads sideways in
  `styles_page.png`, the sheet is stored rotated. Tell the user that positions refer to the
  displayed orientation, and give positions with room names as well as x, y.
- "No vector line work found" means the PDF is a scan. Stop: ask for the CAD export, not a scan.

### 2. Agree where equipment can go
Do this before any design work. Ask these together, for each floor:
- **Allowed areas:** which ceilings, walls, columns or steelwork can be used, and at what height?
- **No-go areas:** private offices, WCs, plant rooms, customer areas, or anywhere the look matters?
- **Clearances:** what must be avoided, such as robots, cranes, sprinklers, lighting or racking?
- **Access:** can it be reached for installation and maintenance, and is a lift platform needed?
- **Cabling and power:** where are the comms rooms and cable routes, and how long can the runs be?
- **Main equipment:** where can the head-end go, and is there roof space for an outside antenna if one
  is needed?
- **Permissions:** does a landlord, fire officer or insurer need to agree?

**If nobody knows yet**, propose this and mark it `"assumed"`:
- allowed: corridors, open-plan ceilings, and warehouse or production steelwork;
- no-go: private offices, meeting rooms, WCs, changing rooms, stairs, lifts, stores and plant rooms.

Write the areas into `project.json` as `mounting` (see `references/project-schema.md`), reading the
coordinates off the 5 m grid in `styles_page.png`. Then draw them:
```
python "$SKILL/scripts/planner.py" mounting project.json
```
This needs only `pdf`, `scale` and `mounting`. Use the scale the doors suggest in step 1, not the printed
one, if they differ. It writes `output/mounting.png`: green is allowed, red is
no-go. Show it to the user and ask them to confirm it or mark it up. From then on:
- `search` only tries allowed places, at the height agreed for each zone;
- `run` prints `WARNING: MOUNTING` for any radio in the wrong place or at the wrong height;
- `summary.json` records whether the areas were confirmed or assumed.

Record the answers on clearances, access, cabling, head-end and permissions in `mounting.notes`. The
code can't check those, so check each proposed position against them yourself.

If step 3 changes the scale, rescale these coordinates by new scale ÷ old scale and draw the plan again.

### 3. Set the size
- **Check the scale with the doors. Never trust the printed scale on its own:** sheets are often
  re-plotted at another size.
  - Rule of thumb: a door is about 762 mm wide (2'6", 30"). Once you know that, you can measure
    anything on the drawing.
  - Apply it to the **narrowest common door**. Offices and other commercial buildings also have many
    doors of about 840–1010 mm, so using a typical door there makes the building too small.
  - `inspect` does this automatically and prints `Door scale check OK` or a WARNING with the scale
    the doors suggest. `walls` and `run` repeat the warning.
  - Confirm with a second measurement: a labelled room area or a known dimension. If they disagree
    with the printed scale, use the measured one, tell the user, and ask them to confirm it.
  - Too few doors to judge: use the room area or dimension alone.
- **Heights:** ask for each area's ceiling height, and for racking its height.
  - Ordinary rooms: assume 2.4 m (about 8 ft) when nobody has given a height, and list it as an
    assumption.
  - Warehouses, production halls, atria and stairs: ask. Don't assume 2.4 m.
  - Compare a mounting zone's `z` with the ceiling there.
- **More than one floor:** make one project per floor, and plan each **whole floor** in one go. Never
  split a floor into separately planned zones: signal passes through the walls between them. An area open
  to the floor above, such as a warehouse, also serves that floor, so add its radios there at their height
  above that floor.
- The model has no loss through floors. Say so in the report.

### 4. Agree the materials
Read `references/materials.md` for the wall library, typical losses, and how drawings usually show
each material. For each style that draws walls, propose an assembly. Then show the user a table
with these columns: style, what it looks like, proposed material, loss at their frequency, and why.
**Wait for their yes** (rule 4).

**Leave unmapped:** furniture, dimensions, gridlines, ceiling grids, text, hatching, room outlines,
and door swing arcs. Unmapped styles are ignored.

**Filled (poché) walls:** a fill and its outline normally show as one style,
`stroke=… fill=…`. Map that one. If a fill and an outline style ever appear separately with the same
segment count, map only one of them.

**Doors are always closed** (the user's standing choice), because people shut them. The planner
puts an `office_door` (about 2–5 dB) in each doorway, found from door swings and door-width gaps. So:
- Leave door styles unmapped, or the doors count twice.
- Check them in `walls.png` (orange). Wide openings without a swing stay open.
- Ask about steel doors and lift doors, and add those as `metal` in `extra_walls`. If nearly all the doors are
  steel, use `door_material`.
- Ask about doors that are always held open, and list them in `open_door_regions`.
- `"doors": "open"` marks a design delivered before this rule. Never change it without telling the user.

If you're unsure about a wall:
- **Coverage questions** (does it reach?): choose the heavier material.
- **Interference questions** (SINR between cells or APs): the lighter material is the cautious
  choice, because heavier walls hide interference.
- Tell the user which way you leaned.

Put the mapping in `project.json`. The template is `assets/project_template.json`, and every key is
described in `references/project-schema.md`.

**Then check the walls before predicting anything:**
```
python "$SKILL/scripts/planner.py" walls project.json
```
- **Read the console:**
  - Any `WARNING ... MISSING` line means a mapped style key isn't in the drawing. Fix it before
    going on.
  - The loss table shows the loss **actually used**. Single-material walls (block, brick,
    concrete) use the drawn thickness, so 140 mm block is about 15 dB at 3.9 GHz, not the library's
    100 mm figure.
- **Open `output/walls.png`** and compare it with `styles_page.png`. Look for:
  - **Missing walls:** the style isn't mapped, or the wall is drawn in another style. Add the style,
    or add the wall in `extra_walls`.
  - **Spurious or doubled walls:** remove them with `remove_wall_regions`. Their wall midpoints must
    fall inside the region.
  - **Gaps at corners and junctions:** these are closed automatically when 0.35 m or less. A wider
    gap that isn't a door needs `extra_walls`.
  - **Wrong materials:** fix the mapping.
  - **The dotted green outline:** this is the assessed area, traced along the wall centrelines. It
    should follow the occupied floor. Use `area_polygon` or `exclude_polygons` to fix it.
- Fix the problem and run the command again until the walls match. Tell the user what you
  corrected.

### 5. Set the target
Propose these and get the user's yes before placing anything:
- **Minimum signal, and over how much of each floor** [95%]:
  - Wi-Fi: −67 dBm for voice/real-time, −72 dBm for data.
  - Cellular RSRP: −105 dBm for coverage, −95 dBm for good.
  - SINR: 10 dB or more for good throughput.
- **Frequency** in GHz (Wi-Fi 5 GHz → 5.5; UK n77 → 3.9; 2.4 GHz → 2.44). One frequency per project, so
  make one project per band.
- **Channel width:** Wi-Fi 20/40/80/160/320 MHz; NR at 30 kHz up to 100 MHz; LTE 1.4–20 MHz.
- **The device people will use:** its height above the floor (`rx_height_m`) and its antenna gain
  (`rx_gain_dbi`, from the datasheet). Ask for both. If nobody knows, use 1 m and 0 dBi and list them as
  assumptions. With several devices, plan for the weakest.
- **Signal bending round corners:** leave `"diffraction": true` in new projects. When comparing with another
  tool, match its diffraction, reflection, frequency, device height and device gain settings first.
- **Power (EIRP) per radio** in dBm (Wi-Fi AP 20; private 5G small cell 24–30). Confirm that the figure is
  EIRP. With several operators, ask whether it is **per operator or shared**: four operators sharing 24 dBm
  get 18 dBm each, so plan at 18.
- **Does that power need a licensed or operator-connected system?** Check the current rules for the
  country, and tell the user before designing. UK example: licence-exempt multi-operator repeaters are
  limited to 10 dBm per 5 MHz and to certain bands (SI 2022/595 as amended by SI 2024/136).
- **Shared cell?** Can several radio units run as **one shared cell** (multi-RU, DAS)? This decides
  whether overlapping radios interfere.

### 6. Place the radios
- Coordinates are in metres from the **top-left** of the displayed page, with y increasing
  downwards. Read positions off the 5 m grid in `walls.png` or `styles_page.png`.
- Only use places agreed in step 2.
- **To find the best spot** for one radio while the others stay fixed:
  ```
  python "$SKILL/scripts/planner.py" search project.json --radio AP1 [--objective p10|cover|sinr]
         [--min-cover 99] [--step 1] [--grid 0.5] [--min-sep 2] [--top 5]
  ```
  - **Objectives:**
    - `p10` maximises the 10th-percentile signal;
    - `cover` maximises the % of area meeting the threshold;
    - `sinr` maximises the 10th-percentile SINR;
    - `--objective sinr --min-cover 99` gives the best SINR among positions that keep 99% coverage.
  - **Candidates:** inside the agreed mounting areas, every `--step` m, at least 0.3 m from any wall and
    `--min-sep` m from the other radios of the same technology. A small zone always gets at least one
    position if one fits.
  - **Accuracy:** the search predicts on a coarser `--grid`, so its figures differ slightly from
    the final run.
  - **Open `search_<radio>.png`** and check the best spot against `mounting.notes` (clearances, access, cabling).
  - **If the target can't be met from the agreed places,** stop and show the user the gap. Offer the
    choice: open up another area, add radios, or accept the gap.
- **To work out how many radios are needed:**
  1. Start with one radio and search for its position with `cover`.
  2. If coverage is short, look at the map. A shortfall inside an enclosed concrete space (stair,
     lift, plant) usually needs a radio **inside** it; ask the user whether that space must be
     covered.
  3. Otherwise add a radio where coverage is weakest and search for its position.
  4. Re-search the earlier radios once, using `--objective sinr --min-cover <target>`.
  5. Repeat until the targets are met.
  6. Report each step as an option (coverage against SINR), not just the final answer.
- **Wi-Fi channels:** give neighbouring APs different channels (`"channel"` strings). Radios with
  the same channel string interfere with each other; different strings don't interfere at all,
  because partial channel overlap isn't modelled.
- **Private 5G:**
  - Independent cells on one shared channel interfere where they overlap, so SINR drops as you add
    cells.
  - If the product supports multi-RU shared cells or DAS, give the radios the same `"cell"` id. Their
    power then adds and they don't interfere with each other. They also share one cell's capacity;
    mention this.
  - Only use `"cell"` when the user confirms the equipment can do it. Otherwise present it as an
    option for them to check with the vendor.

**Run the prediction:**
```
python "$SKILL/scripts/planner.py" run project.json
```
This writes the heatmaps (`best_dbm`, `sinr`, plus `rsrp` for cellular), `walls.png` and
`summary.json`. Look at every image before writing about it. Things to check:
- **Holes or shadows:** behind concrete cores or lift shafts.
- **SINR collapse:** between co-channel cells.
- **Straight streaks of unexpectedly strong signal:** a sign of a wall gap that `walls.png` missed;
  go back to the wall check in step 4.
- **Edge pixels:** pixels just outside the external wall are an artefact of the grid, not a result.
- **`WARNING: MOUNTING` lines:** move that radio, or get the user to agree the new place and update
  `mounting`.

For variants, such as different cell counts, copy `project.json` with a different `"output"`
folder, so each option keeps its own summary.

### 7. Test the assumptions
The wall and racking materials are usually assumptions, so find out what happens if they are wrong.
1. Copy the project for each case and change one thing: the next heavier plausible wall, steel-faced
   panels, racking as `metal`. Then make one copy with all of them together.
2. Check that each copy really changed: compare the loss table with the original.
3. Run each copy with the same radios, and note the coverage.
4. Where the target is missed, find the fewest radios that meet it, still inside the mounting areas.
5. Give the user the range, such as "6 if the walls are as assumed, 8 if one is worse, 12 if all are",
   and say which fact would narrow it.

### 8. Report
Use `references/report-template.md`. Take every number from `summary.json`. Include:
- the draft status and margin;
- where equipment can go, whether that was confirmed or assumed, and by whom;
- the wall mapping with the losses used;
- the radio table, with positions also described by room;
- results against each target;
- the options considered, and the range from step 7;
- weak areas and what to do about them;
- the limitations in `references/method.md` that matter for this building;
- next steps.

## When the user has survey data
Calibration needs measured values at known positions: at least 20 points, spread across the
different wall situations, taken with the radios exactly as configured in the project.

1. Put the measurements in a CSV with the columns `point,x,y,measured_dbm`. Use RSSI or channel
   power for Wi-Fi, and RSRP for NR or LTE.
2. Run:
   ```
   python "$SKILL/scripts/planner.py" calibrate project.json survey.csv --name "Survey 2027-01-12"
   ```
   It compares the measurements with the **unmargined** prediction. It prints the bias, σ and the
   worst points, writes `calibration_points.csv`, and suggests a `"calibration"` entry.
3. Deal with any warnings before you use that entry:
   - **Fewer than 20 points:** collect more.
   - **Bias over 3 dB:** wrong materials, EIRP, heights or channels. Fix those and run it again
     rather than covering the error with σ.
4. When you use the entry:
   - A model that predicts too strong (negative bias) has the bias added to the margin.
   - A model that predicts too weak is not credited.
5. Re-run the prediction. The draft watermark goes, and the report says it is calibrated against
   that survey.

A comparison against another planning tool (`scripts/benchmark/`) goes through the same arithmetic,
but it **cannot** go into `calibration` (rule 2).

## Troubleshooting
- **"no candidate positions":** the mounting zones are too small, too near walls, or outside the floor
  area. Check `mounting.png`.
- **"unknown wall assemblies":** use the names in `references/materials.md`. To add a material,
  edit `LIBRARY` in `scripts/materials.py` and say so in the report.
- **"no walls extracted" or a MISSING warning:** the style keys must match the `inspect` output
  character for character. Copy them from the latest `inspect` run.
- **Slow run:** use `"grid_m": 0.5` while iterating and 0.25 for the final run.
- **Self-test:** `python "$SKILL/scripts/tests/test_engine.py"` should report all checks passing.
