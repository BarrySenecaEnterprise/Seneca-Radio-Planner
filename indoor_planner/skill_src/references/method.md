# Method, assumptions and limits

Use this file to explain results and to write the report's limitations section.

## Propagation model
This is a multi-wall model (COST 231 / Motley-Keenan family) for one floor:

    PL(d) = FSPL(f, 1 m) + 10·n·log10(d3D) + Σ wall losses crossed by the straight ray

- `d3D` includes the antenna height `z` and the receiver height `rx_height_m` (1 m by default).
- **Device antenna gain** (`rx_gain_dbi`, 0 by default) is added to all received power, so RSRP and Wi-Fi
  signal rise by the same amount. SINR only improves where noise, not interference, is the limit.
- `n` = 2 (free space) by default, because walls are counted explicitly. The 1 m intercept matches
  the 3GPP TR 38.901 InH-LOS intercept.
- **Wall loss** depends on the angle at which the ray crosses the wall (ITU-R P.2040 slab, TE/TM
  average). Beyond `max_incidence_deg` (80° by default) the loss is held at its 80° value. This
  keeps grazing losses realistic whether or not `diffraction` is on.
- **Bending round corners** (`"diffraction": true`): where a wall losing more than 6 dB blocks the straight
  path, the model also tries one bend round each wall end and outside corner. It uses the ITU-R P.526
  knife-edge loss plus the walls crossed on the way, and keeps whichever path is stronger.
  - Checked against the uniform theory of diffraction for a solid 90° corner (office core, 3.7 and
    5 GHz): the model loses about 2 dB more than a metal corner and 1 dB more than an absorbing one.
  - One bend only, and never over the top of racking or screens. Both choices are cautious.
- **Each wall is charged once per crossing.** Hits closer together than 0.15 m along the ray are
  merged and only the largest loss counts, so wall junctions and overlapping corners are not
  double-counted.
- **Double-line walls:** two parallel CAD lines become one centreline wall, with the gap between
  them as the thickness.
- **Gaps at corners and T-junctions:** wall ends are extended across gaps of 0.35 m or less to the
  centreline of the wall they meet. Without this, paired walls stop half a thickness short and leave
  slots that signal leaks through. Door openings are wider and are
  handled separately.
- **Shared cells:** radios with the same `cell` id act as one cell (multi-RU / DAS). Their received
  powers add and they don't interfere with each other. Combining effects such as timing and
  coherence are ignored.

## Metrics
- **Wi-Fi:** best-server channel power, called RSSI in surveys.
- **NR/LTE:**
  - **RSRP** = channel power − 10·log10(12·N_RB). N_RB comes from TS 38.101-1 / 36.101. This
    assumes the reference signals are not power-boosted.
  - **Serving cell:** chosen on RSRP.
- **SINR:**
  - **Interference:** every other radio with the same `channel` string, at full power (100% load).
  - **Noise:** −174 dBm/Hz + 10·log10(bandwidth) + noise figure (7 dB).
  - **Which way it errs:** this is a pessimistic downlink SINR. Real networks with partial load do
    better.

## Draft margin
Uncalibrated wanted signal is reduced by 1.2816·σ, the one-sided 90% point of a normal
distribution, with σ = 6 dB assumed. That gives 7.7 dB. It means: "the real signal should be at
least this good at about 90% of locations, if the model's errors are like typical multi-wall
errors."
- Interference is not reduced, so SINR is pessimistic as well.
- **After calibration:**
  - σ comes from survey data.
  - A model that predicted too strong has its bias added to the margin.
  - A model that predicted too weak is not credited.

## Not modelled
For each item, which way it pushes the results:

| Not modelled | Effect on predictions |
|---|---|
| Corridor waveguiding and reflections | Pessimistic: real signal is often stronger along corridors |
| Bending round wall ends and door openings, if `diffraction` is off | Pessimistic behind heavy walls |
| Bending over racking or screens; more than one bend | Pessimistic |
| MIMO and throughput | No effect on signal level; the model can't give Mbps |
| Furniture, people, racking, ceiling voids, suspended services | **Optimistic:** these add loss, and racking/warehouses can be much worse |
| Rebar meshes, foil-backed insulation, metal studs beyond +1 dB | Optimistic where present; map such walls to `metal` if known |
| Other floors (slab loss, inter-floor interference) | Missing coverage from neighbours is pessimistic; missing interference is optimistic for SINR |
| Antenna patterns (all radios omni) | Either way: matters for directional or ceiling-mount patterns with downtilt |
| Uplink (client power, gNB sensitivity) | Optimistic for cell edge: UE uplink often limits private 5G range |
| Partial Wi-Fi channel overlap; adjacent-channel interference | Optimistic for SINR |
| Partial cell load / scheduling | Pessimistic for SINR (assumes 100% load) |
| Walls not full height (glass screens to 2.4 m, low partitions) | Pessimistic |
| Doors, with `"doors": "open"` | Optimistic: 2–5 dB per office door, 30 dB for steel |
| Steel doors closed as ordinary `office_door` | Optimistic: set `door_material` or add them in `extra_walls` |

## Inputs that most change the answer
1. **External glazing** (`glazing_double` vs `glazing_irr`): about 18 dB difference.
2. **Core wall material and thickness:** the main cause of shadows.
3. **EIRP and mounting height:** directly in the link budget.
4. **The drawing scale:** a wrong scale skews every distance.
5. **For SINR:** the number of co-channel radios and the channel plan.

## PDF reading
- **Backends:** PyMuPDF, or pdfplumber when PyMuPDF isn't installed. Both give identical walls on
  the test plan. pdfplumber can't see PDF layers or line opacity, so invisible lines become
  candidate walls; check `walls.png`.
- **Not handled:**
  - scanned or raster PDFs;
  - clipping paths: the hidden parts of clipped lines are still read;
  - walls whose two faces are drawn in different styles. These come out as two single-line walls
    and are charged twice when crossed at an angle wider than the 0.15 m merge distance.
