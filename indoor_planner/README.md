# Indoor RF planner

Predicts single-floor Wi-Fi, private 5G and LTE coverage from a vector PDF floor plan. It reads the
walls from the PDF, looks up their losses (ITU-R P.2040), runs a multi-wall propagation model and
draws the heatmaps. Uncalibrated results carry a 7.7 dB pessimistic margin and are marked as drafts.

## Layout
| Path | What |
|---|---|
| `planner.py` | Command line: `doctor`, `inspect`, `mounting`, `walls`, `run`, `search`, `calibrate` |
| `engine.py`, `materials.py`, `pdf_walls.py` | Propagation model, wall library, PDF wall extraction |
| `tests/test_engine.py` | Self-checks: `python tests/test_engine.py` |
| `examples/` | Synthetic test office and example projects |
| `benchmark/` | Pack for comparing against another planning tool |
| `skill_src/` | Claude Skill instructions and reference docs |
| `build_skill.py` | Builds the skill into `../dist/` |

## The Claude Skill
```
python build_skill.py            # builds ../dist/indoor-rf-planner/ and ../dist/indoor-rf-planner.zip
python build_skill.py --install  # also copies it to ~/.claude/skills/ for Claude Code
```
- **Claude desktop or web app:** upload `indoor-rf-planner.zip` under Settings → Capabilities →
  Skills. Code execution must be on.
- **Claude Code:** the `--install` copy is picked up automatically. Start a new session and ask for
  an indoor coverage prediction.

Change the code here and the docs in `skill_src/`, then rebuild. Don't edit `dist/` by hand.

## Licence
The planner is AGPL-3.0-or-later (see `../LICENSE`). PyMuPDF, the optional faster PDF reader, is
also AGPL, so the two fit together; without it the planner uses pdfplumber (MIT).
