# Wall library

The values are losses in dB for one crossing at normal incidence (straight through), and at 45° for
5.5 GHz. Layered assemblies use ITU-R P.2040 material properties with a single-slab transmission
model, averaged over ±10% thickness. `glazing_irr` uses the 3GPP TR 38.901 IRR-glass formula, and
`metal` is a fixed 30 dB. Source of truth: `LIBRARY` in `scripts/materials.py`.

| Assembly | 2.4 GHz | 3.5 GHz | 3.9 GHz | 5.5 GHz | 6.5 GHz | 5.5 GHz at 45° | Construction |
|---|---:|---:|---:|---:|---:|---:|---|
| `plasterboard_stud` | 3.1 | 3.7 | 3.7 | 3.0 | 2.6 | 3.7 | 2×12.5 mm board on metal studs; +1 dB studs/fixings |
| `blockwork_100` | 8.0 | 10.2 | 11.0 | 13.9 | 15.6 | 14.6 | 100 mm dense block (as concrete) |
| `brick_102` | 3.2 | 3.4 | 3.5 | 3.5 | 3.7 | 4.0 | half-brick wall |
| `brick_215` | 5.9 | 6.1 | 6.2 | 6.5 | 6.7 | 7.0 | one-brick wall |
| `cavity_external` | 12.3 | 14.6 | 15.5 | 18.4 | 20.3 | 19.5 | brick + cavity + block; +1 dB insulation/ties |
| `concrete_200` | 14.4 | 18.9 | 20.4 | 26.2 | 29.6 | 27.5 | reinforced core wall (rebar not modelled) |
| `concrete_300` | 20.9 | 27.5 | 29.7 | 38.3 | 43.4 | 40.2 | 300 mm concrete |
| `glass_partition` | 3.3 | 2.4 | 1.7 | 0.9 | 2.6 | 0.8 | 12 mm toughened clear glass |
| `glazing_double` | 3.8 | 5.7 | 6.1 | 6.5 | 5.6 | 6.2 | clear double glazing |
| `glazing_irr` | 23.7 | 24.1 | 24.2 | 24.6 | 24.9 | 24.6 | metal-oxide coated (low-E) glass |
| `wood_door` | 0.7 | 1.3 | 1.4 | 1.8 | 2.1 | 1.9 | 44 mm solid timber door |
| `office_door` | 2.3 | 3.1 | 3.2 | 4.2 | 4.6 | 4.7 | **default for closed doors:** 44 mm solid-core door (as chipboard), including FD30 |
| `metal` | 30.0 | 30.0 | 30.0 | 30.0 | 30.0 | 30.0 | steel door / lift shaft / foil-backed |
| `racking` | 10.0 | 10.0 | 10.0 | 10.0 | 10.0 | 10.0 | **assumption:** one row of loaded racking |

**Racking:** add each rack row as an `extra_walls` line with a `height`, e.g. 1 m below the ceiling.
Signal from a high antenna then passes over the top. The 10 dB is an assumption, not a measured or
published value, so always run the design again with the rows as `metal` and report both.

**Drawn thickness:**
- The single-material assemblies (blockwork, both bricks, both concretes) use the wall thickness
  measured on the drawing when the wall is drawn as two lines. A 250 mm core wall drawn as
  `concrete_200` is modelled at 250 mm.
- The other assemblies always use the construction in the table.

**Glass dips at some frequencies:** thin glass has interference minima and maxima. The 12 mm pane's
low loss at 5.5 GHz is physics, not a typo.

## Recognising materials on a drawing

UK architectural CAD conventions vary between practices. The legend or title block is the best
evidence when there is one. Typical cues:

| Looks like | Usually | Assembly |
|---|---|---|
| Thick double line on the building perimeter, often with a cavity line between | External cavity wall | `cavity_external` |
| Solid filled (poché) or hatched walls round lifts and stairs, 200–300 mm | Concrete core / shear wall | `concrete_200` (≤ 250 mm) or `concrete_300` |
| Thin double line about 100–150 mm apart, internal, no fill | Plasterboard stud partition | `plasterboard_stud` |
| Double line about 100 mm apart with block hatch, or labelled "blockwork" | Block wall; risers, comms rooms, WCs | `blockwork_100` |
| Thin line, often blue/cyan, in the facade line between wall stubs | Window | `glazing_double`; use `glazing_irr` if the spec says low-E / solar control |
| Single thin line or lines inside a partition run, often cyan | Glazed partition / screen | `glass_partition` |
| Small rectangle inside the lift core opening | Lift door | `metal` |
| Line marked "FD30/FD60" or with a door swing arc | Door | Closed automatically as `office_door` (see `doors` in project-schema.md); `metal` if steel |
| Furniture blocks, dashed lines, grid lines, dimensions, text, swing arcs | Not a wall | leave unmapped |

**Window glazing:** modern offices (roughly post-2010 builds or refurbishments) often have low-E
coated glass, which is 20 dB or more. If the floor will be covered from outside or near windows,
ask; otherwise choose `glazing_irr` for coverage questions.

## Adding a material
Add an `Assembly` to `LIBRARY` in `scripts/materials.py`:
- Use layers of known P.2040 materials: concrete, brick, plasterboard, wood or glass.
- Use `extra_db` for things the layers miss.
- Note the source in `note`.

Tell the user you've done it, and list the new assembly in the report.
