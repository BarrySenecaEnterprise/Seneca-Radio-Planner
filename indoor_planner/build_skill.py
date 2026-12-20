# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Seneca Enterprise Ltd. Part of Seneca Radio Planner; see LICENSE.
"""Assemble the Claude Skill from this folder.

  python build_skill.py            -> ../dist/indoor-rf-planner/ and ../dist/indoor-rf-planner.zip
  python build_skill.py --install  -> also copy to ~/.claude/skills/indoor-rf-planner (Claude Code)

The .zip is what you upload in Claude (Settings > Capabilities > Skills).
Edit code here and docs in skill_src/, then rebuild; never edit dist/ by hand.
"""
import argparse, os, shutil, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = "indoor-rf-planner"
DIST = os.path.join(os.path.dirname(HERE), "dist")
CODE = ["engine.py", "materials.py", "pdf_walls.py", "planner.py"]
TESTS = ["tests/test_engine.py", "tests/make_test_plan.py"]
EXAMPLES = ["examples/test_office.pdf", "examples/ground_truth.json", "examples/project_wifi.json",
            "examples/project_n77.json", "examples/project_n77_single.json"]
BENCH = ["benchmark/BENCHMARK.md", "benchmark/checkpoints.csv", "benchmark/compare.py"]


def build():
    out = os.path.join(DIST, NAME)
    if os.path.exists(out):
        shutil.rmtree(out)
    shutil.copytree(os.path.join(HERE, "skill_src"), out, ignore=shutil.ignore_patterns("__pycache__"))
    for rel in CODE + TESTS + EXAMPLES + BENCH:
        dst = os.path.join(out, "scripts", rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(os.path.join(HERE, rel), dst)
    lic = os.path.join(os.path.dirname(HERE), "LICENSE")       # AGPL: every copy carries the licence
    if os.path.exists(lic):
        shutil.copy2(lic, os.path.join(out, "LICENSE"))
    zpath = os.path.join(DIST, NAME + ".zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for root, _, files in os.walk(out):
            for f in files:
                full = os.path.join(root, f)
                z.write(full, os.path.join(NAME, os.path.relpath(full, out)))
    return out, zpath


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--install", action="store_true")
    a = ap.parse_args()
    out, zpath = build()
    print(f"built {out}\nzip   {zpath} ({os.path.getsize(zpath)/1024:.0f} KB)")
    if a.install:
        dst = os.path.join(os.path.expanduser("~"), ".claude", "skills", NAME)
        if os.path.exists(dst):
            shutil.rmtree(dst)
        shutil.copytree(out, dst)
        print(f"installed {dst}")
