# Test ladder for the outdoor planner

Fourteen made-up LIDAR scenes (1 m GeoTIFF height maps, house outlines, a normal project file), simplest first,
each adding one thing. Every scene runs through the planner exactly as a real project does, and the
results at 4-6 spots are checked against hand sums written separately (plain loops, formulas written out again).

    python ladder.py           build the scenes in scenes/, run them, print the checks (ladder_results.json)
    python ladder_picture.py   draw ladder.png

| Step | Scene | What it checks |
|---|---|---|
| 1 | Open ground, flat then rising | 3GPP open-ground loss with distance; rising ground changes little (3GPP uses mast height above its own ground) |
| 2 | Three panel antennas | antenna pattern, beam, downtilt, behind the mast |
| 3 | Earth bank | bending over a hill, no upper limit |
| 4 | Two banks, then trees | two hills (at least the 3GPP built-up figure), leaves behind a hill |
| 5 | One house | bending over both roof edges, at most the 3GPP built-up figure; building-entry loss indoors |
| 6 | Indoors behind another house | building-entry loss on top of the house in front |
| 7 | Street of five houses | shadow, then recovery over open ground behind the last house |
| 8 | Suburban setting | the suburban (SMa) formulas; typical roof height measured from the outlines (6.0 m) |
| 9 | Belt of trees | loss for each metre of leaves on the path |
| 10 | Trees in front of and behind a house | low trees under the path over the roof not counted; trees behind added |
| 11 | Real-looking street | pitched roofs, shrubs under 2 m, 10 cm LIDAR noise |
| 12 | Same street at 2 m pixels | the 1 m files run at 2 m, as real projects are |
| 13 | Safety margin | 1.28 x spread, at least 6 dB: 7.7 dB in the open, 10.3 dB behind obstacles (suburban) |
| 14 | Two masts | signal quality (SINR) with a second mast on the same channel, and the phone's signal back (uplink) |

Result (20 December 2026): 93 of 93 checks (72 spots) agree with the hand sums to 0.01 dB.

What this proves: the planner does what its method says. It does not prove the method matches real signal;
only measurements can do that.

Seen along the way:
- 10 cm LIDAR noise changes results by under 0.1 dB (step 11 against step 7 and 10).
- 2 m pixels against 1 m: within 0.1 dB at every spot (step 12 against step 11).
- Where the path rises clear of the treetops (step 9, 480-507 m) the signal climbs smoothly from -103 to -96 dBm.
