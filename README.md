# Seneca Radio Planner

Two radio coverage planners, packaged as Claude skills.

| Folder | What it does |
|---|---|
| `indoor_planner/` | Indoor Wi-Fi, private 5G (NR) and LTE coverage from vector PDF floor plans: wall materials (ITU-R P.2040), multi-wall model, signal, RSRP and SINR heatmaps, radio placement search, survey calibration. Skill: `indoor-rf-planner`. |
| `outdoor_planner/` | Outdoor and outdoor-to-indoor private 5G and LTE coverage from LIDAR (terrain, buildings, trees): 3GPP TR 38.901 path loss, ITU-R P.526 diffraction, foliage loss, RSRP, SINR and uplink maps for QGIS. Skill: `outdoor-rf-planner`. |
| `Test ladder/` | Picture and results of the outdoor planner's 14-step test ladder (made-up LIDAR scenes checked against hand sums). |

Results are uncalibrated design estimates until checked against a site survey.

## Build and test

    cd indoor_planner  && python tests/test_engine.py    && python build_skill.py --install
    cd outdoor_planner && python tests/test_outdoor.py   && python build_skill.py --install

`build_skill.py` writes the skill folder and zip to `../dist/` (not tracked) and, with `--install`,
copies it to `~/.claude/skills/`.
