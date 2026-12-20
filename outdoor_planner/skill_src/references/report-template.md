# Report template

Fill it in from `summary.json`. Delete any section that doesn't apply.

---

# {Site}: outdoor {LTE / private 5G} coverage prediction

> **{UNCALIBRATED DESIGN ESTIMATE | Calibrated against {survey}}.** Signal levels include a pessimistic
> margin of {min}–{max} dB (90% location confidence). Confirm with a survey before committing to coverage.

**Prepared:** {date}. **Frequency:** {f} GHz. **Map resolution:** {r} m.

## Summary
- {How far it reaches: "Covers x% of outdoor ground within 250 m, y% from 250 to 500 m."}
- {What limits it: power, trees, buildings or the uplink.}
- {The recommendation.}

## Masts
| Mast | Position | Height | Power into antenna | Gain | EIRP | Antenna | Channel |
|---|---|---|---|---|---|---|---|

## Results
| Distance from mast | Outdoor area at or above {thr} dBm |
|---|---|

{Indoor result, uplink result, rsrp.png, state.png}

## What could change this
| If… | Result |
|---|---|

## Assumptions and limits
- **Height data:** {source, resolution}. {Buildings from LIDAR / OS / OpenStreetMap.}
- {Whatever was assumed: position, power, gain, height, target.}
- {The limits in method.md that matter here.}

## Spectrum and site
- {Licence needed for this band and power.} {Planning, power, backhaul, access.}

## Next steps
1. {Survey to calibrate.}
2. {Confirm the mast position and permissions.}

{Data credit: Contains Environment Agency information © Environment Agency and database right. Open Government Licence v3.0.}
