# Benchmark pack: our indoor planner vs a commercial tool

This is a **model-to-model comparison**. It shows where the two tools disagree, which catches gross errors in either one. It is **not calibration**: that needs measured signal levels from a real building. Compare *unmargined* predictions. Our 7.7 dB uncalibrated margin is a design policy, not part of the model, so `checkpoints.csv` holds our values without it.

## 1. Floor plan
- Import `test_office.pdf`: A3, scale **1:100**. Calibrate on the 36000 mm dimension line under the building (it runs from 3 m to 39 m on the page).
- Origin for all coordinates below: the **top-left corner of the page**. x runs right and y runs down, in metres. One floor; ceiling height **3.0 m**; client/receiver height **1.0 m**.

## 2. Wall materials
Do **two runs**:
- **Run A (matched):** create custom materials with exactly these losses. Any remaining difference then comes from the propagation engines, not the material data.
- **Run B (tool defaults):** use the other tool's closest built-in material. This tests our material library.

| Our assembly | Thickness (mm) | Loss @ 3.9 GHz (dB) | Loss @ 5.5 GHz (dB) | Closest typical library material |
|---|---|---|---|---|
| cavity_external | 300 | 15.5 | 18.4 | Brick/block exterior wall |
| glazing_double | 100 | 6.1 | 6.5 | Window, double glazed (not low-E) |
| plasterboard_stud | 100 | 3.7 | 3.0 | Drywall / plasterboard |
| glass_partition |  | 1.7 | 0.9 | Glass partition (clear) |
| concrete_200 | 200 | 20.4 | 26.2 | Concrete 200 mm (core) |
| metal |  | 30.0 | 30.0 | Metal / elevator door |
| blockwork_100 | 100 | 11.0 | 13.9 | Block / concrete 100 mm |

Losses are at normal incidence. Our model raises them at oblique angles; most commercial tools use a flat value per wall.

## 3. Walls (centrelines, metres)
| Assembly | x1 | y1 | x2 | y2 |
|---|---|---|---|---|
| cavity_external | 3.15 | 3.15 | 38.85 | 3.15 |
| cavity_external | 3.15 | 3.15 | 3.15 | 24.85 |
| cavity_external | 38.85 | 3.15 | 38.85 | 24.85 |
| cavity_external | 14.0 | 24.85 | 20.0 | 24.85 |
| cavity_external | 3.15 | 24.85 | 8.0 | 24.85 |
| cavity_external | 26.0 | 24.85 | 30.0 | 24.85 |
| cavity_external | 36.0 | 24.85 | 38.85 | 24.85 |
| glazing_double | 20.0 | 24.85 | 26.0 | 24.85 |
| glazing_double | 8.0 | 24.85 | 14.0 | 24.85 |
| glazing_double | 30.0 | 24.85 | 36.0 | 24.85 |
| plasterboard_stud | 9.0 | 3.3 | 9.0 | 9.0 |
| plasterboard_stud | 14.0 | 3.3 | 14.0 | 9.0 |
| plasterboard_stud | 29.0 | 3.3 | 29.0 | 9.0 |
| plasterboard_stud | 34.0 | 3.3 | 34.0 | 9.0 |
| plasterboard_stud | 11.5 | 9.0 | 16.5 | 9.0 |
| plasterboard_stud | 6.0 | 9.0 | 10.5 | 9.0 |
| plasterboard_stud | 36.5 | 9.0 | 38.7 | 9.0 |
| plasterboard_stud | 27.0 | 9.0 | 29.0 | 9.0 |
| plasterboard_stud | 24.1 | 9.0 | 26.0 | 9.0 |
| plasterboard_stud | 3.3 | 9.0 | 5.0 | 9.0 |
| plasterboard_stud | 34.0 | 9.0 | 35.5 | 9.0 |
| plasterboard_stud | 16.5 | 9.0 | 17.9 | 9.0 |
| glass_partition | 29.0 | 9.0 | 34.0 | 9.0 |
| concrete_200 | 18.0 | 3.3 | 18.0 | 9.1 |
| concrete_200 | 24.0 | 3.3 | 24.0 | 9.1 |
| concrete_200 | 21.2 | 9.0 | 24.1 | 9.0 |
| concrete_200 | 17.9 | 9.0 | 20.0 | 9.0 |
| metal | 20.0 | 9.0 | 21.2 | 9.0 |
| blockwork_100 | 33.0 | 19.0 | 33.0 | 24.7 |
| blockwork_100 | 33.0 | 19.0 | 36.5 | 19.0 |
| blockwork_100 | 37.5 | 19.0 | 38.7 | 19.0 |

The PDF already shows these. The table is for checking that the tool's wall tracing matches.

## 4. Radios. Use generic **omnidirectional** antennas if the tool allows, otherwise note the model used.

**Scenario W: Wi-Fi, 5 GHz (centre 5.5 GHz), 20 MHz channels**

| Name | x | y | Height (m) | EIRP (dBm) | Channel |
|---|---|---|---|---|---|
| AP1 | 8 | 15 | 2.7 | 20 | 36 |
| AP2 | 20 | 15 | 2.7 | 20 | 52 |
| AP3 | 32 | 15 | 2.7 | 20 | 100 |
| AP4 | 11.5 | 6 | 2.7 | 20 | 149 |
| AP5 | 26.5 | 6 | 2.7 | 20 | 36 |

**Scenario N: private 5G n77, 3.9 GHz, 100 MHz, 30 kHz SCS**

| Name | x | y | Height (m) | EIRP (dBm, total) | RSRP basis |
|---|---|---|---|---|---|
| gNB1 | 23 | 18 | 3.0 | 30 | 273 RB × 12 = 3276 subcarriers, so RSRP = power − 35.2 dB |

## 5. Read-offs
For each point in `checkpoints.csv`, read the other tool's predicted **best-AP RSSI** (scenario W) and **RSRP** (scenario N). Enter them in the last two columns. If the tool can export the heatmap grid, export it as well.

Then run:
```
python benchmark/compare.py benchmark/checkpoints.csv
```
The script reports bias (whether we read higher or lower), RMSE and the worst points, by area type, so any disagreement can be traced to walls, the core or open space.
