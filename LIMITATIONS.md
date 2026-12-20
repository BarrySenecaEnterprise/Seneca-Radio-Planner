# Limits: read before relying on a result

Seneca Radio Planner gives **cautious first estimates**. It has been checked against hand calculations and
independent code, but **not yet calibrated against field measurements**. Treat every result as a design
estimate to be confirmed by a site survey.

## Both planners

- **Uncalibrated margin.** Uncalibrated runs subtract a margin of 1.2816 × σ (σ at least 6 dB, so 7.7 dB or
  more) and are watermarked as drafts. That figure assumes errors are random and evenly spread. It does not
  cover a systematic bias in the model, so it is **not a proven 90% confidence level**.
- **Comparing with another planning tool is not calibration.** Model-against-model checks find set-up
  mistakes. They can't tell you which model matches reality.
- **RSRP** is the channel power spread equally over the reference signals, with no power boosting.
- **SINR** assumes every cell in the plan is fully loaded. Outdoors, masts not in the plan are covered by a
  fixed allowance added to the noise (3 dB by default), not modelled.
- **Uplink** is limited by noise only: it ignores uplink interference, power control and body loss. A pass
  shows the device can reach the mast, not that a service will work.
- **Shared cells** (several radios, one cell id) add the radios' power and ignore timing and combining effects.

## Outdoor planner

| Limit | Which way it pushes results |
|---|---|
| Path loss uses 3GPP TR 38.901, a statistical model valid to about 5 km (10 km for RMa). The planner warns beyond that | Either way |
| Behind buildings, the loss is never more than the 38.901 built-up (NLOS) figure, so the deepest shadow right behind a large building is not shown | **Optimistic** directly behind large buildings |
| Behind hills there is no such cap; three-edge diffraction is used | Can be pessimistic on rounded hills |
| The three-edge diffraction (worst edge plus one each side, with a taper) is Deygout-style, not a full ITU-R P.526 terrain method | Either way |
| Loss behind rows of houses differs by about 10 dB between published methods. The suburban setting sits in the middle | Either way: only a drive test settles it |
| On sloping ground, path loss uses the mast and device heights above their own ground, as 38.901 does | Either way, small except on steep sites |
| Trees are treated as solid from the ground to the canopy top, with in-leaf (Weissberger) loss | Either way |
| Environment Agency LIDAR is mostly flown in winter, so deciduous canopy may be thinner or lower than in summer | **Optimistic** in summer |
| Shrubs under 2 m are ignored | Optimistic where hedges are dense |
| Building-entry loss uses one depth (5 m) and one building type for every building | **Optimistic** deep inside large industrial buildings |
| Reflections (e.g. off warehouse walls), cranes and containers not in the LIDAR are not modelled | Either way |
| Antennas use the 38.901 parametric pattern; no vendor pattern files yet. On blocked paths, antenna gain uses the direct line to the device | Either way |
| Holes in the LIDAR are filled in; the planner warns and maps where | Unreliable near holes |
| Building outlines estimated from LIDAR (the `fetch` command) have only been checked by eye on one suburban area | Either way |

## Indoor planner

| Limit | Which way it pushes results |
|---|---|
| Furniture, people, racking, ceiling voids and services are not modelled | **Optimistic**: racking in warehouses can be much worse |
| Rebar, foil-backed insulation and metal studs only if mapped as such | Optimistic where present |
| One floor only: no slab loss and no interference from other floors | Missing coverage from neighbours is pessimistic; missing interference is optimistic for SINR |
| Corridor waveguiding and reflections are not modelled | Pessimistic along corridors |
| One bend round corners at most, never over racking or screens | Pessimistic |
| All indoor radios are omni | Either way for directional or ceiling-mount antennas |
| Partial Wi-Fi channel overlap and adjacent-channel interference are not modelled | Optimistic for SINR |
| Doors modelled open unless a door style is mapped | Optimistic: 2–5 dB per office door, about 30 dB for steel |
| Walls are read from the PDF's line styles; a scanned drawing can't be used | Needs a vector CAD export |

## What would improve it most

Survey measurements at known positions, with the radio set-up recorded. See "Help wanted" in the
[README](README.md).
