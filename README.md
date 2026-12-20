# Seneca Radio Planner

Open-source radio coverage planning for **private 5G (NR), LTE and Wi-Fi**, from [Seneca Enterprise Ltd](https://www.senecaenterprise.com).

- **Outdoor:** private 5G and LTE masts over real terrain, buildings and trees, from LIDAR height data.
  In England it downloads Environment Agency 1 m LIDAR for a postcode by itself. Maps open in QGIS ready-styled.
- **Indoor:** Wi-Fi, private 5G and LTE from a CAD floor plan exported as a PDF. Each drawing style is mapped to a
  wall material, and walls take their loss from ITU-R P.2040.

Both run as plain Python command-line tools. Both are also packaged as **Claude skills**: Claude reads the
drawing or site, asks about materials and power, runs the planner, checks every picture and drafts the report.

> **Results are design estimates until checked by a site survey.** Uncalibrated runs subtract a cautious
> margin and are watermarked "UNCALIBRATED DESIGN ESTIMATE". See [LIMITATIONS.md](LIMITATIONS.md) before
> relying on any result.

![Predicted 4G/5G signal draped over 3D LIDAR of a suburb](docs/images/coverage_3d.png)

### Outdoor: from LIDAR to coverage

| Every house and tree, from open LIDAR | Signal shadows behind houses and trees |
|---|---|
| ![3D LIDAR of a suburban area with houses in white, trees in green and a mast in red](docs/images/lidar_3d.png) | ![Close-up of predicted signal at street level, shadowed behind houses and trees](docs/images/shadows_closeup.png) |

### Indoor: from floor plan to coverage

![An office floor plan drawing beside the same plan coloured by predicted Wi-Fi signal](docs/images/indoor_pdf_to_map.png)

| Wi-Fi, walls by material | Private 5G small cells |
|---|---|
| ![3D cut-away office with walls coloured by material and Wi-Fi signal on the floor](docs/images/indoor_wifi_3d.png) | ![3D cut-away office with private 5G signal from two small cells](docs/images/indoor_5g_3d.png) |

<sub>Outdoor images: an example 20 m mast (three panels, 1 W each, LTE 2.1 GHz) on Environment Agency 1 m LIDAR,
which contains Environment Agency information © Environment Agency and database right (Open Government Licence v3.0).
Indoor images: the planner's made-up test office. All are draft, uncalibrated predictions with the cautious margin included.</sub>

## What is in it

| Folder | What it does |
|---|---|
| [`outdoor_planner/`](outdoor_planner/README.md) | Rays from each mast over the DTM/DSM with 4/3-earth curvature; 3GPP TR 38.901 path loss (UMa, UMi, RMa, suburban); ITU-R P.526 knife-edge diffraction with a three-edge Deygout-style combination; Weissberger foliage loss; 38.901 building-entry loss; antenna patterns with tilt; RSRP, SINR and uplink SNR; coverage by distance; path profiles. |
| [`indoor_planner/`](indoor_planner/README.md) | Reads walls from vector PDFs and checks the drawing scale from door widths; ITU-R P.2040 wall materials; multi-wall model; signal, RSRP and SINR heatmaps; search for the best radio position; calibration from survey points. |
| [`Test ladder/`](Test%20ladder/README.md) | 14 made-up LIDAR scenes, simplest first, each checked against hand calculations. |

## Quick start (no Claude needed)

Python 3.10 or later.

```
git clone https://github.com/BarrySenecaEnterprise/Seneca-Radio-Planner.git
cd Seneca-Radio-Planner

# outdoor
cd outdoor_planner
pip install -r skill_src/requirements.txt
python planner.py doctor
python planner.py run examples/project_n77.json          # synthetic site; maps go to examples/out_n77/
python planner.py fetch --postcode "AB1 2CD" --size 4000 --out mysite/   # real EA LIDAR (England)

# indoor
cd ../indoor_planner
pip install -r skill_src/requirements.txt
python planner.py doctor
python planner.py run examples/project_wifi.json          # synthetic office; maps go to examples/out_wifi/
```

Each planner's own README explains the project file, commands and outputs.

## Using it with Claude

```
cd outdoor_planner && python build_skill.py --install     # or indoor_planner
```

- **Claude Code:** the skill is installed to `~/.claude/skills/`. Start a new session and ask for a coverage plan.
- **Claude apps:** upload the zip from `dist/` under Settings → Capabilities → Skills (code execution on).

## Tests

```
python outdoor_planner/tests/test_outdoor.py   # about 2 minutes, includes the 14-step test ladder
python indoor_planner/tests/test_engine.py
```

The tests check the code against hand calculations, independent code and known-bad inputs. They show the
planners do what their method says. They do **not** show the method matches real signal: only measurements
can do that.

![The 14-step test ladder](Test%20ladder/ladder.png)

## Help wanted: survey measurements

The most useful contribution is **measured signal at known positions** (RSRP for 5G/LTE, RSSI for Wi-Fi), with
the radio set-up that produced it. Each planner has a `calibrate` path that turns surveys into a measured
margin. Please open an issue to share data or discuss a site.

Bug reports, test cases and corrections to the method are welcome as issues or pull requests.

## Surveys and designs

The planners give a cautious first estimate. For a measured survey, a calibrated design, or help planning a
private 5G or Wi-Fi network, contact **Seneca Enterprise Ltd**:

- Barry J Weaver
- Website: [www.senecaenterprise.com](https://www.senecaenterprise.com)
- LinkedIn: [linkedin.com/in/barry-j-w-352aa05](https://www.linkedin.com/in/barry-j-w-352aa05)

## Licence

Copyright (C) 2026 Seneca Enterprise Ltd.

Free software under the **GNU Affero General Public License v3.0 or later** ([LICENSE](LICENSE)). You may use,
change and share it. If you share a changed version, or offer it to others over a network (for example as a
web service), you must make your source code available under the same licence. There is **no warranty**.

Third-party data and libraries keep their own licences:
- Environment Agency LIDAR is under the Open Government Licence; the planner shows the required credit.
- PyMuPDF (optional, indoor) is AGPL.
- The other Python libraries are permissive (BSD, MIT or similar).
