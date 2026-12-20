# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Seneca Enterprise Ltd. Part of Seneca Radio Planner; see LICENSE.
"""The 14-step test ladder. The scenes and hand sums live in the planner's own tests
(outdoor_planner/tests/test_ladder.py); this keeps the scenes here and saves the results.

  python ladder.py            build the scenes in scenes/, run them, print the checks, write ladder_results.json
  python ladder_picture.py    draw ladder.png
"""
import json, os, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "outdoor_planner", "tests"))
import test_ladder                                      # noqa: E402
from test_ladder import *                               # noqa: E402,F401,F403

_run_all = test_ladder.run_all
HERE = os.path.dirname(os.path.abspath(__file__))       # this folder again: the import above brings in the tests folder's HERE


def run_all(folder=os.path.join(HERE, "scenes")):
    return _run_all(folder)


if __name__ == "__main__":
    S = list(run_all()); bad = tot = 0; out = []
    for s in S:
        for q in s["rows"]:
            for name, got, want in q["checks"]:
                ok = abs(got - want) <= 0.25; bad += not ok; tot += 1
                print(f"step {s['n']:2d}  {'PASS' if ok else 'FAIL'}  {q['d']:5.0f} m  {name:15s} planner {got:7.2f}  hand {want:7.2f}")
            out.append({k: (bool(v) if isinstance(v, (bool, np.bool_)) else v) for k, v in q.items()})
    print(f"\n{tot - bad} of {tot} checks within 0.25 dB of the hand sums")
    json.dump(out, open(os.path.join(HERE, "ladder_results.json"), "w"), indent=1)
