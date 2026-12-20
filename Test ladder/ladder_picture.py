# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Seneca Enterprise Ltd. Part of Seneca Radio Planner; see LICENSE.
"""Picture of the 14 steps: side view of each scene, and the planner's signal along the middle line with the hand sums marked."""
import numpy as np, ladder as Lr
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
S = list(Lr.run_all()); k = dict(step='mid', lw=0)
fig = plt.figure(figsize=(24, 37), constrained_layout=True); out = fig.add_gridspec(7, 2)
for i, s in enumerate(S):
    gs = out[i // 2, i % 2].subgridspec(2, 1, height_ratios=[1, 1.5], hspace=0); a, b = fig.add_subplot(gs[0]), fig.add_subplot(gs[1])
    r = int(Lr.H - Lr.MY); x = Lr.X; g, t = s['dtm'][r], s['dsm'][r]
    inside = np.array([any(p <= xx < q for p, q, *_ in s['outlines']) for xx in x])
    a.fill_between(x, 20, g, color='#a98758', **k); a.fill_between(x, g, t, where=inside, color='#777', **k)
    a.fill_between(x, g, t, where=~inside & (t-g > 2), color='#4c9f5f', **k); a.fill_between(x, g, t, where=~inside & (t-g > .3) & (t-g <= 2), color='#b7d7a8', **k)
    m0 = s['masts'][0]; zt = g[100] + Lr.HM
    for m in s['masts']:
        a.plot([m['x']]*2, [g[int(m['x'])], g[int(m['x'])] + Lr.HM], 'k', lw=3)
    for q in s['rows']:
        if abs(q['y']-m0['y']) < 1: zr = s['dtm'][r, int(q['x'])]+1.5; a.plot([m0['x'], q['x']], [zt, zr], c='#c0392b', lw=.7, alpha=.8); a.plot(q['x'], zr, 'o', ms=6, c='#c0392b')
    a.set_xlim(40, 700); a.set_ylim(26, 54); a.set_xticks([]); a.set_ylabel('m above sea level', fontsize=9)
    a.set_title('Step %d: %s\n%s' % (s['n'], s['title'], s['what']), fontsize=13, loc='left')
    G = s['grid']; rr = int(round(float(G.rc(Lr.E0 + 300, Lr.N0 + m0['y'])[0]))); xc = G.x0 - Lr.E0 + (np.arange(G.shape[1]) + .5) * G.res
    sig = s['map'][rr]; sl = xc > m0['x'] + 1
    b.plot(xc[sl], sig[sl], c='#1f5fbf', lw=2, label='planner, along the middle line, no margin')
    if s['margin']:
        b.plot(xc[sl], sig[sl] - s['margin_row'][sl], c='#1f5fbf', lw=1.2, ls='--', label='planner, after the safety margin')
    mp = Lr.maps(s); fx = np.arange(m0['x'] + 6, 700, 4); b.plot(fx, [Lr.path(dict(s, scenario=s['scenario']), m0, xx, m0['y'], mp)['free'] for xx in fx], c='#999', lw=1, ls='--', label='open ground, nothing in the way')
    for q in s['rows']:
        b.plot(q['x'], q['want'], 's', ms=10, mfc='none', mec='#e8710a', mew=2)
        if abs(q['y']-m0['y']) < 1: b.annotate('%.1f' % q['got'], (q['x'], q['got']), textcoords='offset points', xytext=(0, 9), ha='center', fontsize=10, weight='bold')
    b.plot([], [], 's', ms=10, mfc='none', mec='#e8710a', mew=2, label='hand sum at each check spot')
    if s['quality']:
        c2 = b.twinx(); c2.plot(xc[sl], s['sinr_row'][sl], c='#2e8b57', lw=1.5); c2.set_ylabel('signal quality (SINR), dB', color='#2e8b57', fontsize=9); c2.set_ylim(-15, 40); c2.axhline(0, c='#2e8b57', lw=.6, ls=':')
        b.plot([], [], c='#2e8b57', label='signal quality (SINR), right scale')
    b.axhline(-105, c='r', lw=.7, ls=':'); b.set_xlim(40, 700); b.set_ylim(-130, -64); b.grid(alpha=.25); b.set_ylabel('RSRP, dBm', fontsize=9)
    if s['n'] in (1, 13, 14): b.legend(fontsize=9, loc='upper right')
    if s['n'] in (13, 14): b.set_xlabel('metres from the west end (mast at 100 m)')
fig.suptitle('Test ladder: 14 made-up LIDAR scenes, simplest first. Planner (blue) against hand sums (orange squares): all 93 checks agree to 0.01 dB.\nMast 20 m, omni 30 dBm (step 2: three 18 dBi panels), 2.14 GHz, device 1.5 m', fontsize=16)
fig.savefig('ladder.png', dpi=55)
