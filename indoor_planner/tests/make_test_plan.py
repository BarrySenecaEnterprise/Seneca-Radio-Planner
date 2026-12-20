# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Seneca Enterprise Ltd. Part of Seneca Radio Planner; see LICENSE.
"""Draw a CAD-style test office floor plan as a vector PDF (A3, 1:100).

36 x 22 m office: cavity external walls with south windows, plasterboard
meeting rooms, a concrete core (filled poche) with a steel lift door, a glass
fronted room, a blockwork comms room, plus desks, door swings, dimensions and
text that the extractor must ignore. Writes the PDF and the true wall
centrelines for checking the extractor.
"""
import json
import os

from reportlab.lib.pagesizes import A3, landscape
from reportlab.pdfgen import canvas

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "examples")
os.makedirs(OUT, exist_ok=True)

PW, PH = landscape(A3)
MPP = 0.0254 / 72 * 100   # metres per point at 1:100
truth = []                # (assembly, x1, y1, x2, y2, thickness or None)


def P(x, y):
    return x / MPP, PH - y / MPP


def style(c, rgb, w, dash=None):
    c.setStrokeColorRGB(*rgb); c.setLineWidth(w)
    c.setDash(*dash) if dash else c.setDash([])


def line(c, x1, y1, x2, y2):
    c.line(*P(x1, y1), *P(x2, y2))


def double_wall(c, x1, y1, x2, y2, t, asm):
    """Wall drawn as its two faces, t apart (axis-aligned)."""
    h = t / 2
    if y1 == y2:
        line(c, x1, y1 - h, x2, y2 - h); line(c, x1, y1 + h, x2, y2 + h)
    else:
        line(c, x1 - h, y1, x2 - h, y2); line(c, x1 + h, y1, x2 + h, y2)
    truth.append((asm, x1, y1, x2, y2, t))


c = canvas.Canvas(os.path.join(OUT, "test_office.pdf"), pagesize=(PW, PH))

# --- external cavity wall, 300 mm, centreline on rectangle 3.15..38.85 x 3.15..24.85
style(c, (0, 0, 0), 0.7)
X0, Y0, X1, Y1, T = 3.15, 3.15, 38.85, 24.85, 0.3
double_wall(c, X0, Y0, X1, Y0, T, "cavity_external")          # north
double_wall(c, X0, Y0, X0, Y1, T, "cavity_external")          # west
double_wall(c, X1, Y0, X1, Y1, T, "cavity_external")          # east
windows = [(8, 14), (20, 26), (30, 36)]
xs = [X0] + [v for w in windows for v in w] + [X1]
for a, b in zip(xs[::2], xs[1::2]):                            # south, with window gaps
    double_wall(c, a, Y1, b, Y1, T, "cavity_external")
style(c, (0, 0.627, 0.753), 0.25)                              # glazing in the gaps
for a, b in windows:
    double_wall(c, a, Y1, b, Y1, 0.1, "glazing_double")

# --- plasterboard meeting rooms on the north side (100 mm)
style(c, (0, 0, 0), 0.35)
for x in (9, 14, 29, 34):
    double_wall(c, x, 3.3, x, 9, 0.1, "plasterboard_stud")
for a, b in [(3.3, 5), (6, 10.5), (11.5, 16.5)]:               # corridor wall with door gaps
    double_wall(c, a, 9, b, 9, 0.1, "plasterboard_stud")
double_wall(c, 16.5, 9, 17.9, 9, 0.1, "plasterboard_stud")
double_wall(c, 24.1, 9, 26, 9, 0.1, "plasterboard_stud")
double_wall(c, 27, 9, 29, 9, 0.1, "plasterboard_stud")
double_wall(c, 34, 9, 35.5, 9, 0.1, "plasterboard_stud")
double_wall(c, 36.5, 9, 38.7, 9, 0.1, "plasterboard_stud")

# --- glass-fronted room 29..34 (single line)
style(c, (0, 0.467, 0.8), 0.5)
line(c, 29, 9, 34, 9); truth.append(("glass_partition", 29, 9, 34, 9, None))

# --- concrete core 18..24 x 3.3..9, 200 mm walls drawn as filled poche
c.setStrokeColorRGB(0.25, 0.25, 0.25); c.setFillColorRGB(0.627, 0.627, 0.627); c.setLineWidth(0.25); c.setDash([])
for (x1, y1, x2, y2) in [(18, 3.3, 18, 9.1), (24, 3.3, 24, 9.1), (17.9, 9, 20, 9), (21.2, 9, 24.1, 9)]:
    if x1 == x2:
        rx, ry = P(x1 - 0.1, y2); c.rect(rx, ry, 0.2 / MPP, (y2 - y1) / MPP, stroke=1, fill=1)
    else:
        rx, ry = P(x1, y1 + 0.1); c.rect(rx, ry, (x2 - x1) / MPP, 0.2 / MPP, stroke=1, fill=1)
    truth.append(("concrete_200", x1, y1, x2, y2, 0.2))
style(c, (0.8, 0, 0), 0.5)                                     # steel lift doors
line(c, 20, 9, 21.2, 9); truth.append(("metal", 20, 9, 21.2, 9, None))

# --- blockwork comms room, SE corner (100 mm)
style(c, (0, 0, 0), 0.5)
double_wall(c, 33, 19, 33, 24.7, 0.1, "blockwork_100")
double_wall(c, 33, 19, 36.5, 19, 0.1, "blockwork_100")
double_wall(c, 37.5, 19, 38.7, 19, 0.1, "blockwork_100")

# --- clutter the extractor must ignore: desks, door swings, dimensions, text
style(c, (0.5, 0.5, 0.5), 0.25)
for row in range(3):
    for col in range(6):
        x, y = 5 + col * 4.2, 12 + row * 3.6
        c.rect(*P(x, y + 0.8), 1.6 / MPP, 0.8 / MPP, stroke=1, fill=0)
        c.rect(*P(x + 1.6, y + 0.8), 1.6 / MPP, 0.8 / MPP, stroke=1, fill=0)
for x in (5, 10.5, 16.5, 26, 35.5):                            # door swings (arcs)
    cx, cy = P(x, 9)
    c.arc(cx, cy - 1 / MPP, cx + 2 / MPP, cy + 1 / MPP, 0, 90)
    line(c, x, 9, x, 10)
style(c, (0.5, 0.5, 0.5), 0.18, ([4, 2], 0))
line(c, 3, 27, 39, 27); line(c, 3, 26.5, 3, 27.5); line(c, 39, 26.5, 39, 27.5)
c.setFont("Helvetica", 9); c.setFillColorRGB(0, 0, 0)
c.drawString(*P(20, 27.6), "36000")
for label, x, y in [("MEETING 1", 4.5, 6), ("MEETING 2", 10, 6), ("MEETING 3", 14.8, 6), ("CORE", 20.2, 6),
                    ("MEETING 4", 25, 6), ("BOARDROOM", 30.2, 6), ("MEETING 5", 34.8, 6),
                    ("OPEN PLAN", 18, 16), ("COMMS", 35, 22)]:
    c.drawString(*P(x, y), label)
c.drawString(*P(3, 1.8), "TEST OFFICE - GROUND FLOOR - SCALE 1:100 @ A3")
c.showPage(); c.save()

json.dump([dict(assembly=a, x1=x1, y1=y1, x2=x2, y2=y2, thickness=t) for a, x1, y1, x2, y2, t in truth],
          open(os.path.join(OUT, "ground_truth.json"), "w"), indent=1)
print(f"wrote {OUT}/test_office.pdf with {len(truth)} true walls")
