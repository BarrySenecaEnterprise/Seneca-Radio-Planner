# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Seneca Enterprise Ltd. Part of Seneca Radio Planner; see LICENSE.
"""Extract walls from a vector PDF floor plan (CAD export).

Every stroked line/rectangle on the page is grouped by drawing style
(line width, colour, dash pattern, PDF layer). The user maps styles to wall
assemblies in the project file; unmapped styles (furniture, dimensions, text,
door swings) are ignored.

CAD drawings usually show a wall as two parallel lines (its two faces). Those
pairs are merged into one centreline wall, with the gap as its thickness, so a
signal crossing the wall is charged once rather than twice.

Handled: rotated pages (geometry is put in the displayed frame), invisible
(zero-opacity) lines, Bezier curves (tessellated, so curved walls can be mapped),
faces of different lengths (leftover lengths stay as single-line walls).
Not handled: clipping paths (hidden portions of lines are still extracted),
scanned (raster) PDFs, walls whose two faces are drawn in different styles.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass

import numpy as np

# PDF backend: PyMuPDF (fast, AGPL) if installed, else pdfplumber (MIT).
# Both give the same style keys and coordinates for the same file, except that
# pdfplumber does not report PDF layers or opacity (invisible lines are kept).
try:
    import fitz  # PyMuPDF
    BACKEND = "pymupdf"
except ImportError:  # pragma: no cover - exercised via force_backend in tests
    fitz = None
    BACKEND = "pdfplumber"


def _backend(force=None):
    b = force or BACKEND
    if b == "pymupdf" and fitz is None:
        raise ImportError("PyMuPDF not installed")
    return b

PT_TO_M = 0.0254 / 72  # one PDF point at 1:1


@dataclass
class Wall:
    x1: float
    y1: float
    x2: float
    y2: float
    assembly: str
    thickness: float | None = None  # metres, None if drawn as a single line
    style: str = ""
    height: float | None = None     # metres above floor; None = floor to ceiling

    @property
    def length(self):
        return math.hypot(self.x2 - self.x1, self.y2 - self.y1)


def _hex(c):
    if c is None:
        return "none"
    return "#" + "".join(f"{int(round(v * 255)):02x}" for v in c[:3])


def style_key(path) -> str:
    parts = []
    if path.get("color") is not None:
        parts.append(f"stroke={_hex(path['color'])} w={path.get('width') or 0:.2f}")
    if path.get("fill") is not None:
        parts.append(f"fill={_hex(path['fill'])}")
    dashes = path.get("dashes")
    if dashes and dashes not in ("[] 0", "[] 0.0"):
        parts.append(f"dash={dashes}")
    if path.get("layer"):
        parts.append(f"layer={path['layer']}")
    return " ".join(parts) or "unstyled"


def _bezier(p0, p1, p2, p3, n=8):
    ts = np.linspace(0, 1, n + 1)
    pts = [((1-t)**3*p0.x + 3*(1-t)**2*t*p1.x + 3*(1-t)*t**2*p2.x + t**3*p3.x,
            (1-t)**3*p0.y + 3*(1-t)**2*t*p1.y + 3*(1-t)*t**2*p2.y + t**3*p3.y) for t in ts]
    return list(zip(pts[:-1], pts[1:]))


def raw_segments(pdf_path: str, page_no: int = 0, backend: str | None = None):
    """(style, x1, y1, x2, y2) in PDF points in the page's displayed (rotated)
    frame, plus the displayed page size."""
    if _backend(backend) == "pdfplumber":
        return _raw_segments_plumber(pdf_path, page_no)
    doc = fitz.open(pdf_path)
    page = doc[page_no]
    rot = page.rotation_matrix          # unrotated -> displayed coordinates
    paths = []                          # [path dict, segment list]
    for path in page.get_drawings():
        stroke_vis = path.get("color") is not None and (path.get("stroke_opacity") is None or path.get("stroke_opacity") > 0)
        fill_vis = path.get("fill") is not None and (path.get("fill_opacity") is None or path.get("fill_opacity") > 0)
        if not (stroke_vis or fill_vis):
            continue                    # invisible geometry
        pairs = []
        for item in path["items"]:
            kind = item[0]
            if kind == "l":
                pairs.append(((item[1].x, item[1].y), (item[2].x, item[2].y)))
            elif kind == "re":
                r = item[1]
                c = [(r.x0, r.y0), (r.x1, r.y0), (r.x1, r.y1), (r.x0, r.y1)]
                pairs += [(c[i], c[(i + 1) % 4]) for i in range(4)]
            elif kind == "qu":
                q = item[1]
                c = [(q.ul.x, q.ul.y), (q.ur.x, q.ur.y), (q.lr.x, q.lr.y), (q.ll.x, q.ll.y)]
                pairs += [(c[i], c[(i + 1) % 4]) for i in range(4)]
            elif kind == "c":
                pairs += _bezier(*item[1:5])
        p = dict(path)
        if not stroke_vis:
            p["color"] = None
        if not fill_vis:
            p["fill"] = None
        # a fill and a stroke of the same outline reported as two paths -> one
        # "stroke+fill" style, as pdfplumber (and most CAD exports) present it
        if paths and _same_outline(paths[-1], p, pairs):
            prev = paths[-1][0]
            merged = dict(prev)
            merged["color"] = prev.get("color") if prev.get("color") is not None else p.get("color")
            merged["width"] = prev.get("width") if prev.get("color") is not None else p.get("width")
            merged["dashes"] = prev.get("dashes") if prev.get("color") is not None else p.get("dashes")
            merged["fill"] = prev.get("fill") if prev.get("fill") is not None else p.get("fill")
            paths[-1][0] = merged
            continue
        paths.append([p, pairs])
    segs = []
    for p, pairs in paths:
        key = style_key(p)
        for (a, b), (c, d) in pairs:
            u = fitz.Point(a, b) * rot
            v = fitz.Point(c, d) * rot
            segs.append((key, u.x, u.y, v.x, v.y))
    rect = page.rect
    doc.close()
    return segs, (rect.width, rect.height)


def _rgb(c):
    """pdfplumber colour (grey, RGB or CMYK tuple, or scalar) -> RGB 0..1."""
    if c is None:
        return None
    if isinstance(c, (int, float)):
        c = (c,)
    c = tuple(float(v) for v in c if isinstance(v, (int, float)))
    if len(c) == 1:
        return (c[0],) * 3
    if len(c) == 3:
        return c
    if len(c) == 4:
        C, M, Y, K = c
        return ((1 - C) * (1 - K), (1 - M) * (1 - K), (1 - Y) * (1 - K))
    return None  # pattern / unknown colour space


def _dash_str(dash):
    """pdfplumber dash ([on, off, ...], phase) -> PyMuPDF style string '[ 4 2 ] 0'."""
    if not dash:
        return None
    arr, phase = dash
    if not arr:
        return None
    fmt = lambda v: f"{v:g}"
    return "[ " + " ".join(fmt(v) for v in arr) + " ] " + fmt(phase)


def _raw_segments_plumber(pdf_path, page_no):
    import pdfplumber
    from types import SimpleNamespace as P
    with pdfplumber.open(pdf_path) as pdf:
        page = pdf.pages[page_no]
        segs = []
        objs = page.objects.get("line", []) + page.objects.get("rect", []) + page.objects.get("curve", [])
        for o in objs:
            stroke = o.get("stroke") and _rgb(o.get("stroking_color")) is not None
            fill = o.get("fill") and _rgb(o.get("non_stroking_color")) is not None
            if not (stroke or fill):
                continue
            key = style_key({
                "color": _rgb(o["stroking_color"]) if stroke else None,
                "width": o.get("linewidth") or 0,
                "fill": _rgb(o["non_stroking_color"]) if fill else None,
                "dashes": _dash_str(o.get("dash")) if stroke else None,
            })
            start = cur = None
            for op in o.get("path") or []:
                kind = op[0]
                if kind == "m":
                    start = cur = op[1]
                elif kind == "l" and cur is not None:
                    segs.append((key, cur[0], cur[1], op[1][0], op[1][1])); cur = op[1]
                elif kind == "c" and cur is not None:
                    pts = [P(x=p[0], y=p[1]) for p in (cur, *op[1:4])]
                    segs += [(key, a[0], a[1], b[0], b[1]) for a, b in _bezier(*pts)]
                    cur = op[3]
                elif kind == "h" and cur is not None and start is not None:
                    if cur != start:
                        segs.append((key, cur[0], cur[1], start[0], start[1]))
                    cur = start
        size = (float(page.width), float(page.height))
    return segs, size


def _same_outline(prev, p, pairs, tol=0.01):
    """prev is fill-only and p stroke-only (or the reverse) with the same geometry."""
    q, qpairs = prev
    one_fill = (q.get("fill") is not None and q.get("color") is None and p.get("color") is not None and p.get("fill") is None)
    one_stroke = (q.get("color") is not None and q.get("fill") is None and p.get("fill") is not None and p.get("color") is None)
    if not (one_fill or one_stroke) or len(qpairs) != len(pairs) or not pairs:
        return False
    # closing segments may be implicit on one side: compare as point sets
    pts = lambda ps: sorted({(round(x / tol), round(y / tol)) for a, b in ps for x, y in (a, b)})
    return pts(qpairs) == pts(pairs)


def style_summary(segs, m_per_pt):
    stats = defaultdict(lambda: [0, 0.0])
    for key, x1, y1, x2, y2 in segs:
        stats[key][0] += 1
        stats[key][1] += math.hypot(x2 - x1, y2 - y1) * m_per_pt
    return sorted(((k, n, L) for k, (n, L) in stats.items()), key=lambda r: -r[2])


def door_widths(segs):
    """Door leaf widths in PDF points (see door_swings)."""
    return [r for r, _, _ in door_swings(segs)]


def door_swings(segs):
    """Door swings as (leaf width, hinge, [where the leaf's free end is when shut]) in PDF points.
    A swing is a quarter-circle arc with a straight line of the same length from its centre to one
    end (the open leaf), so the shut door runs from the hinge to the arc's other end.
    The leaf test rejects chairs, columns, sanitary ware and other curves."""
    if not segs:
        return []
    L = np.array([s[1:5] for s in segs], float)
    ln = np.hypot(L[:, 2] - L[:, 0], L[:, 3] - L[:, 1])
    ang = np.arctan2(L[:, 3] - L[:, 1], L[:, 2] - L[:, 0])
    joined = np.hypot(L[1:, 0] - L[:-1, 2], L[1:, 1] - L[:-1, 3]) < 1e-3
    turn = (ang[1:] - ang[:-1] + np.pi) % (2 * np.pi) - np.pi
    bend = joined & (np.abs(turn) > math.radians(1)) & (np.abs(turn) < math.radians(35))
    order = np.argsort(ln); ln_sorted = ln[order]
    found, i, n = [], 0, len(segs)
    while i < n - 1:
        j = i
        while j < n - 1 and bend[j] and segs[j + 1][0] == segs[i][0] and turn[j] * turn[i] > 0:
            j += 1
        if j - i >= 3:
            q = np.vstack([L[i:j + 1, :2], L[j, 2:]])
            m = q.mean(0); p = q - m
            s = np.linalg.lstsq(np.c_[2 * p, np.ones(len(p))], (p ** 2).sum(1), rcond=None)[0]
            r = math.sqrt(max(s[2] + s[0] ** 2 + s[1] ** 2, 0.0)); c = s[:2] + m
            sweep = math.degrees(abs(turn[i:j].sum())) * (j - i + 1) / (j - i)
            if r > 0 and 70 < sweep < 100 and np.abs(np.hypot(*(q - c).T) - r).max() < 0.02 * r:
                tol = 0.12 * r
                T = L[order[np.searchsorted(ln_sorted, r - tol):np.searchsorted(ln_sorted, r + tol)]]
                dist = lambda a, pt: np.hypot(T[:, a] - pt[0], T[:, a + 1] - pt[1]) < tol
                shut = [o for e, o in ((q[0], q[-1]), (q[-1], q[0])) if any((dist(a, c) & dist(2 - a, e)).any() for a in (0, 2))]
                if shut:
                    found.append((r, c, shut))
        i = j + 1
    out, seen = [], []                                        # the same swing drawn twice counts once
    for r, c, shut in found:
        if not any(abs(r - r2) < 0.02 * r and np.hypot(*(c - c2)) < 0.05 * r for r2, c2 in seen):
            seen.append((r, c)); out.append((r, c, shut))
    return out


def _nearest_on_walls(p, A, B):
    """Distance from point p to each wall segment, and the closest point on each."""
    v = B - A
    t = np.clip(((p - A) * v).sum(1) / np.maximum((v ** 2).sum(1), 1e-12), 0, 1)
    q = A + t[:, None] * v
    return np.hypot(*(p - q).T), q


def find_doors(walls, swings_m, assembly, min_gap=0.65, max_gap=1.25, reach=0.4):
    """Shut doors as Walls, with the number found from swings and from gaps.

    1. Each door swing (metres) whose shut leaf starts or ends at a wall becomes a door, stretched to
       meet the walls either side so the frame leaves no slot.
    2. A gap of min_gap to max_gap between two walls in line with each other is a door too, with or
       without a swing. Wider gaps without a swing stay open: they are more likely to be openings.
    Racking and other part-height items are ignored, so aisles are not closed.
    """
    full = [w for w in walls if w.height is None and w.assembly != "racking" and w.length > 1e-6]
    if not full:
        return [], 0, 0
    S = np.array([[w.x1, w.y1, w.x2, w.y2] for w in full], float)
    A, B = S[:, :2], S[:, 2:]
    U = (B - A) / np.hypot(*(B - A).T)[:, None]
    doors = []

    def covered(p, q):
        """Something in line with p-q already fills its middle."""
        u = (q - p) / np.hypot(*(q - p)); m = (p + q) / 2
        if (( _nearest_on_walls(m, A, B)[0] < 0.2) & (np.abs(U @ u) > 0.94)).any():
            return True
        return any(_nearest_on_walls(m, np.array([[d.x1, d.y1]]), np.array([[d.x2, d.y2]]))[0][0] < 0.3 for d in doors)

    for r, hinge, shut in swings_m:
        best = None
        ends = [(np.asarray(hinge, float), np.asarray(e, float)) for e in shut]
        filled = [covered(p, q) for p, q in ends]             # then only a door that fits between two walls is believed
        for (p, q), done in zip(ends, filled):
            (dp, np_), (dq, nq) = _nearest_on_walls(p, A, B), _nearest_on_walls(q, A, B)
            if done or (max if any(filled) else min)(dp.min(), dq.min()) > reach:
                continue
            score = min(dp.min(), reach) + min(dq.min(), reach)
            if best is None or score < best[0]:
                best = (score, np_[dp.argmin()] if dp.min() <= reach else p, nq[dq.argmin()] if dq.min() <= reach else q)
        if best and np.hypot(*(best[2] - best[1])) > 0.5 * r:
            doors.append(Wall(*map(float, (*best[1], *best[2])), assembly, None, "door swing"))
    from_swings = len(doors)

    E, D = np.vstack([A, B]), np.vstack([-U, U])              # wall ends and the direction pointing out of each
    long_ = np.tile(np.hypot(*(B - A).T) >= 0.3, 2)
    for i in range(len(E)):
        v = E[i + 1:] - E[i]; L = np.hypot(*v.T)
        near = np.flatnonzero((L >= min_gap) & (L <= max_gap))
        for k in near[np.argsort(L[near])]:
            u, j = v[k] / L[k], i + 1 + k
            if D[i] @ u > 0.98 and -(D[j] @ u) > 0.98 and (long_[i] or long_[j]) and not covered(E[i], E[j]):
                doors.append(Wall(*map(float, (*E[i], *E[j])), assembly, None, "door gap"))
                break
    return doors, from_swings, len(doors) - from_swings


def _subtract(intervals, a, b):
    """Remove [a,b] from a list of disjoint intervals."""
    out = []
    for s, e in intervals:
        if e <= a or s >= b:
            out.append((s, e))
            continue
        if s < a:
            out.append((s, a))
        if e > b:
            out.append((b, e))
    return out


def _intersect(intervals, a, b):
    return [(max(s, a), min(e, b)) for s, e in intervals if min(e, b) > max(s, a)]


def _pair_double_lines(segs_m, min_t, max_t, angle_tol_deg=2.0, parallel_tol=0.01):
    """Merge parallel face-lines into centreline walls.

    Each face keeps track of which parts of its length are still unclaimed, so
    a long face can pair with several shorter ones and any leftover length
    survives as a single-line wall. A pair is accepted only if the spacing is
    within [min_t, max_t] at BOTH ends of the shared run (truly parallel).

    Returns (walls [(x1,y1,x2,y2,thickness)], residuals [(x1,y1,x2,y2)], paired_idx set).
    """
    n = len(segs_m)
    if n == 0:
        return [], [], set()
    p1, p2 = segs_m[:, :2], segs_m[:, 2:]
    d = p2 - p1
    L = np.hypot(d[:, 0], d[:, 1])
    u = d / L[:, None]
    ang = np.degrees(np.arctan2(u[:, 1], u[:, 0])) % 180

    cands = []
    for i in range(n):
        da = np.abs(ang - ang[i]); da = np.minimum(da, 180 - da)
        normal = np.array([-u[i, 1], u[i, 0]])
        for j in np.where((da < angle_tol_deg) & (np.arange(n) > i))[0]:
            b0, b1 = sorted([(p1[j] - p1[i]) @ u[i], (p2[j] - p1[i]) @ u[i]])
            s0, s1 = max(0.0, b0), min(L[i], b1)
            if s1 - s0 <= 0:
                continue
            # spacing of line j from line i at both ends of the shared run
            def gap(s):
                pt = p1[i] + u[i] * s
                # point on j's line at the same along-position
                tj = ((pt - p1[j]) @ u[j])
                pj = p1[j] + u[j] * tj
                return (pj - p1[i]) @ normal
            g0, g1 = gap(s0), gap(s1)
            if np.sign(g0) != np.sign(g1) or abs(abs(g0) - abs(g1)) > max(parallel_tol, 0.05 * abs(g0)):
                continue
            t = (abs(g0) + abs(g1)) / 2
            if min_t <= t <= max_t:
                cands.append((s1 - s0, i, j, s0, s1, t, np.sign(g0)))

    free = {k: [(0.0, L[k])] for k in range(n)}
    cands.sort(key=lambda c: -c[0])
    walls, paired = [], set()
    for _, i, j, s0, s1, t, side in cands:
        normal = np.array([-u[i, 1], u[i, 0]])
        # parts of the shared run still free on face i ...
        for a, b in _intersect(free[i], s0, s1):
            # ... and on face j (map i-positions to j's own coordinate)
            ja = (p1[i] + u[i] * a - p1[j]) @ u[j]
            jb = (p1[i] + u[i] * b - p1[j]) @ u[j]
            lo, hi = min(ja, jb), max(ja, jb)
            for c, e in _intersect(free[j], lo, hi):
                # back to i-coordinates
                ia = (p1[j] + u[j] * c - p1[i]) @ u[i]
                ib = (p1[j] + u[j] * e - p1[i]) @ u[i]
                ia, ib = min(ia, ib), max(ia, ib)
                if ib - ia < 2 * t:        # two end-caps facing each other, not a wall
                    continue
                off = normal * side * t / 2
                A = p1[i] + u[i] * ia + off
                B = p1[i] + u[i] * ib + off
                walls.append((A[0], A[1], B[0], B[1], t))
                free[i] = _subtract(free[i], ia, ib)
                free[j] = _subtract(free[j], c, e)
                paired.update((i, j))
    residuals = []
    for k in range(n):
        for a, b in free[k]:
            if b - a > 1e-6:
                A, B = p1[k] + u[k] * a, p1[k] + u[k] * b
                residuals.append((A[0], A[1], B[0], B[1], k))
    return walls, residuals, paired


def _dedupe(walls, tol=0.01):
    out = []
    for w in walls:
        dup = False
        for o in out:
            if o.assembly != w.assembly:
                continue
            same = (math.hypot(o.x1 - w.x1, o.y1 - w.y1) < tol and math.hypot(o.x2 - w.x2, o.y2 - w.y2) < tol) or \
                   (math.hypot(o.x1 - w.x2, o.y1 - w.y2) < tol and math.hypot(o.x2 - w.x1, o.y2 - w.y1) < tol)
            if same:
                dup = True
                break
        if not dup:
            out.append(w)
    return out


def close_junctions(walls, max_gap=0.35, min_angle_deg=20.0):
    """Extend wall ends across small gaps to the centreline of a crossing wall.

    Pairing two faces gives a centreline only as long as the faces' overlap, so
    walls stop about half a thickness short at L-corners and T-junctions and
    leave slots that signal leaks through. An end is extended (never shortened)
    to where its line meets another non-parallel wall's centreline, if that is
    within max_gap of the end and lies on (or within max_gap of) that wall.
    Door openings are left alone: they are much wider than max_gap.
    """
    if len(walls) < 2:
        return walls
    W = np.array([[w.x1, w.y1, w.x2, w.y2] for w in walls], float)
    out = []
    cos_min = math.sin(math.radians(min_angle_deg))
    for i, w in enumerate(walls):
        p = W[i, :2].copy(); q = W[i, 2:].copy()
        L = float(np.hypot(*(q - p)))
        if L < 1e-6:
            out.append(w); continue
        u = (q - p) / L
        for end in (0, 1):
            e = p if end == 0 else q
            d = -u if end == 0 else u            # outward direction at this end
            best = None
            for j in range(len(walls)):
                if j == i:
                    continue
                a = W[j, :2]; b = W[j, 2:]
                v = b - a
                Lv = float(np.hypot(*v))
                if Lv < 1e-6:
                    continue
                vn = v / Lv
                cross = d[0] * vn[1] - d[1] * vn[0]
                if abs(cross) < cos_min:
                    continue                     # (near) parallel
                # e + s*d = a + r*vn
                diff = a - e
                s_ = (diff[0] * vn[1] - diff[1] * vn[0]) / cross
                r = (diff[0] * d[1] - diff[1] * d[0]) / cross
                if not (1e-4 < s_ <= max_gap):
                    continue
                if not (-max_gap <= r <= Lv + max_gap):
                    continue
                if best is None or s_ < best:
                    best = s_
            if best is not None:
                e += d * best                     # in-place on p or q
        out.append(Wall(float(p[0]), float(p[1]), float(q[0]), float(q[1]), w.assembly, w.thickness, w.style, w.height))
    return out


def extract_walls(pdf_path, style_map, m_per_pt, page_no=0, pair=True,
                  min_t=0.04, max_t=0.6, min_len=0.05, backend=None, close=True):
    """style_map: {style_key: assembly_name}. Returns list[Wall] in metres."""
    segs, _ = raw_segments(pdf_path, page_no, backend)
    by_style = defaultdict(list)
    for key, *xy in segs:
        if key in style_map:
            by_style[key].append(xy)
    walls = []
    for key, xy in by_style.items():
        arr = np.array(xy, float) * m_per_pt
        lens = np.hypot(arr[:, 2] - arr[:, 0], arr[:, 3] - arr[:, 1])
        arr = arr[lens >= min_len]
        asm = style_map[key]
        if not pair:
            walls += [Wall(*s, asm, None, key) for s in arr]
            continue
        paired, residuals, paired_idx = _pair_double_lines(arr, min_t, max_t)
        walls += [Wall(x1, y1, x2, y2, asm, t, key) for x1, y1, x2, y2, t in paired]
        # end-cap = short leftover whose BOTH ends touch the ends of paired faces
        face_ends = np.array([pt for k in paired_idx for pt in (arr[k, :2], arr[k, 2:])]) if paired_idx else np.zeros((0, 2))
        def touches(x, y):
            return len(face_ends) and np.min(np.hypot(face_ends[:, 0] - x, face_ends[:, 1] - y)) < 0.02
        for x1, y1, x2, y2, k in residuals:
            Ls = math.hypot(x2 - x1, y2 - y1)
            if Ls < min_len:
                continue
            if Ls <= max_t and touches(x1, y1) and touches(x2, y2):
                continue
            # leftover tail of a paired face (not a full stand-alone line) shorter than a wall end: skip
            if k in paired_idx and Ls <= max_t:
                continue
            walls.append(Wall(x1, y1, x2, y2, asm, None, key))
    walls = _dedupe(walls)
    return close_junctions(walls) if close else walls


def render_page(pdf_path, page_no=0, zoom=2.0, backend=None):
    """Page as an RGB numpy array for use as a background (displayed frame)."""
    if _backend(backend) == "pdfplumber":
        import pdfplumber
        with pdfplumber.open(pdf_path) as pdf:
            im = pdf.pages[page_no].to_image(resolution=72 * zoom).original.convert("RGB")
            return np.asarray(im).copy()
    doc = fitz.open(pdf_path)
    pix = doc[page_no].get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
    img = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3).copy()
    doc.close()
    return img
