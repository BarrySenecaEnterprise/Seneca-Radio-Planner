# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Seneca Enterprise Ltd. Part of Seneca Radio Planner; see LICENSE.
"""Compare our checkpoint predictions with another tool's.  python compare.py checkpoints.csv"""
import csv, sys, math, statistics as st

rows = list(csv.DictReader(open(sys.argv[1] if len(sys.argv) > 1 else "checkpoints.csv")))
def group(p):
    return "open plan" if p.startswith("OP") else "core" if p.startswith("CORE") else "comms" if p.startswith("COMMS") \
        else "corner" if p.startswith("CORNER") else "meeting rooms"
for label, ours, other in [("Wi-Fi RSSI (5.5 GHz)", "ours_wifi_rssi_dbm", "other_wifi_rssi_dbm"),
                           ("n77 RSRP (3.9 GHz)", "ours_n77_rsrp_dbm", "other_n77_rsrp_dbm")]:
    pairs = [(r["point"], float(r[ours]), float(r[other])) for r in rows if r.get(other, "").strip()]
    if not pairs:
        print(f"{label}: no values entered yet"); continue
    d = [o - t for _, o, t in pairs]           # + means we predict stronger (more optimistic)
    rmse = math.sqrt(sum(x * x for x in d) / len(d))
    print(f"\n{label}: {len(d)} points | bias {st.mean(d):+.1f} dB (+ = we are more optimistic) | "
          f"RMSE {rmse:.1f} dB | spread (sd) {st.pstdev(d):.1f} dB")
    by = {}
    for (p, o, t), x in zip(pairs, d):
        by.setdefault(group(p), []).append(x)
    for gname, xs in by.items():
        print(f"   {gname:14s} n={len(xs):2d}  bias {st.mean(xs):+5.1f} dB  worst {max(xs, key=abs):+5.1f} dB")
    print("   largest differences:", ", ".join(f"{p} {o - t:+.1f}" for p, o, t in sorted(pairs, key=lambda z: -abs(z[1] - z[2]))[:5]))
