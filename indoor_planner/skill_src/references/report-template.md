# Report template

Fill it in from `summary.json` and what the user told you. Keep it short and factual, and delete
any section that doesn't apply. If the user wants a document, render it as a doc or PDF and include
the images.

---

# {Site / floor}: indoor {Wi-Fi / private 5G / LTE} coverage prediction

> **{UNCALIBRATED DESIGN ESTIMATE | Calibrated against {survey}}.** Predicted signal levels include
> a {margin_db} dB pessimistic margin (90% location confidence, σ {σ} dB {assumed | measured}).
> {If draft: Confirm with a site survey before ordering equipment or committing to coverage.}

**Prepared:** {date}. **Drawing:** {pdf}, page {n}, at 1:{scale}. **Frequency:** {f} GHz.
**Assessed floor area:** {assessed_area_m2} m².

## Summary
- {Coverage result against the target, e.g. "96% of the floor meets −105 dBm RSRP after the
  margin."}
- {SINR result, e.g. "Median SINR 42 dB; 99% of the floor is at or above 10 dB."}
- {The main weak area and why, e.g. "Behind the concrete core (Meeting 3): RSRP down to −111 dBm."}
- {The recommendation, e.g. "One gNB at (23, 18) is enough for coverage. A second cell would fix
  the core shadow but cut SINR to a median of 2 dB."}

## Design
| Radio | Location (room) | Position (m) | Height | Tech | Channel / cell | Width | EIRP |
|---|---|---|---|---|---|---|---|
| … | … | (x, y) | z m | … | … | … MHz | … dBm |

{If there are options, such as 1, 2 or 3 cells, or shared vs independent cells: one row per option
with coverage %, SINR P10/median and % of area with SINR ≥ 10 dB.}

## Results
| Metric (after margin) | Value | Target |
|---|---|---|
| Area at or above threshold | {pct}% | {threshold} dBm |
| {RSRP / RSSI} P10 / median | … / … dBm | |
| SINR P10 / median | … / … dB | |
| Area with SINR ≥ 10 dB | …% | |

{Heatmap images: walls.png, best_dbm/rsrp.png, sinr.png}

## Where equipment can go
{Mounting areas: confirmed by {who, when} | ASSUMED, to be confirmed.} {mounting.png}
- **Allowed:** {areas and heights}. **Not allowed:** {areas}.
- **Clearances, access, cabling, head-end and permissions:** {what was agreed, and what is still open}.

## What could change the number of radios
| If… | Area at or above threshold with this layout | Radios needed |
|---|---|---|
| Walls are as assumed | …% | … |
| {one assumption is worse} | …% | … |
| All of them together | …% | … |

## Wall materials used
| Drawing style | Material | Loss used at {f} GHz (`loss_db_used`) | Basis |
|---|---|---|---|
| … | … (at {drawn_thickness_mm} mm if drawn) | … dB | {legend / user confirmed / assumed} |

## Assumptions and limitations
- **Model:** multi-wall model, single floor, omni antennas, 100% load on co-channel interferers,
  device at {rx_height_m} m with {rx_gain_dbi} dBi antenna gain {say "assumed" for anything in
  `device_assumed`}, signal bending round corners {on / off}.
- **Doors:** {closed as {material}, N doors / open}. {Name any doorway left open and why.}
- **Not modelled, with direction of error:** {pick the ones that matter for this building from
  references/method.md, e.g. racking or furniture (optimistic), corridor reflections
  (pessimistic), uplink (optimistic at the cell edge)}.
- **Assumptions:** {anything assumed rather than confirmed: glazing type, wall material, mounting
  areas, room height (`ceiling_height_assumed`)}.
- **Scale:** 1:{scale}, checked against {scale_check.doors} doors {and a labelled room area}. {Say so
  if it differs from the scale printed on the drawing.}

## Next steps
1. {A site survey, or an AP-on-a-stick survey at ~20+ points covering each wall type, to calibrate
   the model.}
2. {Confirm the mounting areas if they were assumed, then power and cabling routes.}
3. {Design changes to consider.}
