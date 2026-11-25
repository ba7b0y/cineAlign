# cineAlign -- aligning film scans in position and colour
#
# Copyright (C) 2026 Dr. R. Henkel
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. See <https://www.gnu.org/licenses/>.
#
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Commercial licences are available for use cases the GPL does not cover.
# Enquiries: license@pixelcircus.com

import numpy as np

FILM_S8 = 'S8'
FILM_R8 = 'R8'

# R8 diagnostics reference (frame height); filtering uses ROI-relative bounds below
R8_NOMINAL_HOLE = 0.12
R8_HOLE_TOL     = 0.06
R8_NOMINAL_GAP  = 0.055
R8_MIN_SEG_FRAC = 0.008   # min bright-run height vs ROI height
R8_MAX_SEG_FRAC = 0.45    # max vs ROI height (reject column-filling glare)
R8_MAX_HOLE_FRAC = 1.35   # max hole vs (nominal + tol) on frame height
R8_MIN_SEG_PX   = 4       # absolute floor for micro-runs (noise / halation spikes)
R8_MIN_DARK_GAP = 2         # min dark rows between consecutive bright runs


def normalize_film_format(fmt):
    return FILM_R8 if fmt == FILM_R8 else FILM_S8


def format_r8_diag(diag):
    if not diag:
        return ""
    stage = diag.get('fail_stage') or 'unknown'
    lines = [f"R8 stage: {stage}"]
    if 'n_bright_segments' in diag:
        lines.append(f"bright segments: {diag['n_bright_segments']}")
    hb = diag.get('hole_px_band')
    gb = diag.get('gap_px_band')
    if hb:
        if hb[0] is not None:
            lines.append(f"segment height (ROI): {hb[0]}\u2013{hb[1]} px")
        if len(hb) > 2:
            lines.append(f"ref hole (frame): ~{hb[2]} px")
    if gb:
        lines.append(f"nominal gap (ref only): ~{gb[2]} px")
    if diag.get('chosen_gap_px') is not None:
        lines.append(f"chosen gap: {diag['chosen_gap_px']} px")
    n_ok = diag.get('holes_passing_filter')
    if n_ok is not None:
        lines.append(f"segments in hole band: {n_ok}")
    segs = diag.get('segments')
    if segs:
        parts = []
        for i, s in enumerate(segs[:8]):
            ys = s.get('abs_start')
            ye = s.get('abs_end')
            ytxt = f"y {ys}\u2013{ye}" if ys is not None else f"roi {s.get('start_roi')}\u2013{s.get('end_roi')}"
            parts.append(f"#{i} {ytxt} h={s['h']}px [{s.get('tag', '?')}]")
        if len(segs) > 8:
            parts.append("\u2026")
        lines.append("segments: " + ", ".join(parts))
    nf = diag.get('filtered_for_pairing')
    if nf is not None:
        lines.append(f"used for pairing: {nf} segment(s)")
    rejects = diag.get('pair_rejects')
    if rejects:
        r0 = rejects[0]
        lines.append(f"example pair reject: {r0.get('reason')}")
    return "\n".join(lines)


def _r8_note_fail(info, stage, **extra):
    if info is None or info.get('film_format') != FILM_R8:
        return
    diag = info.setdefault('r8_diag', {})
    diag['fail_stage'] = stage
    diag.update(extra)
    info['found'] = False
    if info.get('route') == 'none':
        info['route'] = 'too small'
    info['r8_diag_text'] = format_r8_diag(diag)


R8_HOLE_EDGE_TRIM = 0.2  # skip rounded corners at top/bottom of each hole band


def _hole_edge_rows(r0, r1, trim_frac=R8_HOLE_EDGE_TRIM):
    """Use the middle of a hole vertically for a straighter right edge."""
    r0, r1 = int(r0), int(r1)
    h = r1 - r0
    if h < 4:
        return r0, r1
    margin = int(round(h * trim_frac))
    margin = min(margin, max(0, (h - 2) // 2))
    if r0 + margin >= r1 - margin:
        return r0, r1
    return r0 + margin, r1 - margin


def _edge_from_colmed(colmed, x0, wroi, refFrac, reference):
    hthr = refFrac * reference
    hmask = colmed > hthr
    past = np.flatnonzero(~hmask[wroi:])
    if not past.size:
        return None
    i = wroi + int(past[0])
    a = float(colmed[i - 1]) if i > 0 else hthr
    b = float(colmed[i])
    frac = (a - hthr) / (a - b) if a > hthr and a > b else 1.0
    return round(x0 + (i - 1) + frac, 2)


def _shift_from_edge(edge, x1, hRef, wroi):
    xShift = 0
    hroute = 'found'
    if hRef is None:
        xShift = int(round(x1 - edge))
    else:
        off = float(hRef) - edge
        if abs(off) > wroi:
            hroute = 'discarded'
        else:
            xShift = int(round(off))
    return xShift, hroute


def _r8_right_hole_edge(img, dx, x0, x1, reference, refFrac, hRef, wroi, row_ranges, hSearch):
    """Per-hole right edge, then median X — avoids blending unlike hole edges in one profile."""
    rx1 = min(dx, x1 + int(round(hSearch * wroi)))
    per_hole = []
    for r0, r1 in row_ranges:
        r0, r1 = _hole_edge_rows(r0, r1)
        r0 = max(0, r0)
        r1 = min(img.shape[0], r1)
        if r1 <= r0:
            continue
        hstrip = img[r0:r1, x0:rx1]
        if hstrip.ndim == 3:
            hstrip = hstrip.mean(axis=2)
        hstrip = np.ascontiguousarray(hstrip.astype(np.float32))
        if not hstrip.size:
            continue
        colmed = np.median(hstrip, axis=0)
        e = _edge_from_colmed(colmed, x0, wroi, refFrac, reference)
        if e is not None:
            per_hole.append(e)
    if not per_hole:
        return None, 'none', 0, row_ranges, None
    edge = round(float(np.median(per_hole)), 2)
    xShift, hroute = _shift_from_edge(edge, x1, hRef, wroi)
    extra = {'edge_per_hole': per_hole, 'edge_upper': per_hole[0],
             'edge_lower': per_hole[-1] if len(per_hole) > 1 else None}
    return edge, hroute, xShift, row_ranges, extra


def _r8_segment_bounds(roi_h, dy):
    lo = max(R8_MIN_SEG_PX, R8_MIN_DARK_GAP + 1, int(round(R8_MIN_SEG_FRAC * roi_h)))
    hi_roi = int(round(R8_MAX_SEG_FRAC * roi_h))
    hi_frame = int(round((R8_NOMINAL_HOLE + R8_HOLE_TOL) * dy * R8_MAX_HOLE_FRAC))
    hi = max(lo + 1, min(hi_roi, hi_frame))
    return lo, hi


def _r8_vertical(starts, ends, y0, y1, dy):
    roi_h = int(y1 - y0)
    nomHolePx = int(R8_NOMINAL_HOLE * dy)
    nomGapPx = int(R8_NOMINAL_GAP * dy)
    min_h, max_h = _r8_segment_bounds(roi_h, dy)

    segs = [(int(s), int(e), int(e - s)) for s, e in zip(starts, ends)]
    diag = {
        'dy': int(dy),
        'roi_rows_abs': (int(y0), int(y1)),
        'roi_rows_h': roi_h,
        'n_bright_segments': len(segs),
        'hole_px_band': [min_h, max_h, nomHolePx],
        'gap_px_band': [None, None, nomGapPx],
        'nominals_frac': {'hole': R8_NOMINAL_HOLE, 'gap': R8_NOMINAL_GAP},
        'segments': [],
        'holes_passing_filter': 0,
        'filtered_for_pairing': 0,
        'pair_rejects': [],
        'fail_stage': None,
    }
    compact = []
    for i, (s, e, h) in enumerate(segs):
        if h < min_h:
            tag = 'short'
        elif h > max_h:
            tag = 'tall'
        else:
            tag = 'ok'
        diag['segments'].append({
            'start_roi': s, 'end_roi': e, 'h': h,
            'abs_start': int(y0 + s), 'abs_end': int(y0 + e),
            'hole_ok': tag == 'ok', 'tag': tag,
        })
        if tag == 'ok':
            compact.append((s, e))
            diag['holes_passing_filter'] += 1
    diag['filtered_for_pairing'] = len(compact)

    if len(compact) < 2:
        diag['fail_stage'] = 'insufficient_holes'
        return None, diag

    roi_mid = roi_h // 2
    best = None
    for i in range(len(compact) - 1):
        us, ue = compact[i]
        ls, le = compact[i + 1]
        gap = ls - ue
        if gap < R8_MIN_DARK_GAP:
            diag['pair_rejects'].append({'upper': i, 'lower': i + 1, 'reason': 'dark_gap_too_small',
                                         'gap_px': int(gap)})
            continue
        gap_mid = (ue + ls) // 2
        score = abs(gap_mid - roi_mid)
        if best is None or score < best[0]:
            best = (score, us, ue, ls, le)

    if best is None:
        diag['fail_stage'] = 'no_valid_gap_pair'
        return None, diag

    diag['fail_stage'] = 'ok'
    _, us, ue, ls, le = best
    diag['chosen_gap_px'] = int(ls - ue)
    gap_upper = ue + y0
    gap_lower = ls + y0
    sprocketCenter = (gap_upper + gap_lower) // 2
    return {
        'route': 'clean',
        'lo': int(gap_upper),
        'hi': int(gap_lower),
        'center': int(sprocketCenter),
        'size': int(gap_lower - gap_upper),
        'nominal': nomGapPx,
        'bridged': 0,
        'hole_upper_lo': us + y0,
        'hole_upper_hi': ue + y0,
        'hole_lower_lo': ls + y0,
        'hole_lower_hi': le + y0,
        'hole_nominal': nomHolePx,
    }, diag


def sprocketDetectFast(img,
                       roi         = (0.01, 0.06, 0.1, 0.9),
                       thresholds  = (0.35, 0.5),
                       filterSize  = 25,
                       refFrac     = 0.96,
                       nominalSize = 0.23,
                       sizeTol     = 0.06,
                       colStep     = 2,
                       maxGap      = 0.012,
                       horizontal  = False,
                       hRef        = None,
                       hSearch     = 2.0,
                       hBand       = 1.5,
                       film_format = FILM_S8,
                       info        = None):

    film_format = normalize_film_format(film_format)

    dy, dx = img.shape[0], img.shape[1]
    if info is not None:
        info.clear()
        info.update(found=False, route='none', film_format=film_format)

    x0 = int(roi[0]*dx); x1 = int(roi[1]*dx)
    y0 = int(roi[2]*dy); y1 = int(roi[3]*dy)
    if info is not None and film_format == FILM_R8:
        info['roi_px'] = {'x0': x0, 'x1': x1, 'y0': y0, 'y1': y1,
                          'w': x1 - x0, 'h': y1 - y0}

    strip = img[y0:y1, x0:x1:colStep]
    if strip.ndim == 3:
        strip = strip.mean(axis=2)
    strip = np.ascontiguousarray(strip.astype(np.float32))

    rowmed = np.median(strip, axis=1)
    if rowmed.size == 0 or rowmed.max() <= 0:
        _r8_note_fail(info, 'empty_or_dark_roi', rowmed_rows=int(rowmed.size))
        return (0, 0)

    peak = rowmed.max()
    near = rowmed > (0.90 * peak)
    m = np.empty(near.size + 2, np.int8); m[0]=0; m[-1]=0; m[1:-1]=near
    d = np.diff(m)
    s = np.flatnonzero(d ==  1)
    e = np.flatnonzero(d == -1)
    if s.size == 0:
        _r8_note_fail(info, 'no_peak_region')
        return (0, 0)
    kb = int(np.argmax(e - s))
    b_lo, b_hi = s[kb], e[kb]

    c0 = b_lo + (b_hi - b_lo)//3
    c1 = b_hi - (b_hi - b_lo)//3
    if c1 <= c0:
        c0, c1 = b_lo, b_hi
    reference = float(np.median(rowmed[c0:c1]))
    if reference <= 0:
        _r8_note_fail(info, 'reference_brightness_zero')
        return (0, 0)

    thr  = refFrac * reference
    mask = rowmed > thr
    m = np.empty(mask.size + 2, np.int8); m[0]=0; m[-1]=0; m[1:-1]=mask
    d = np.diff(m)
    starts = np.flatnonzero(d ==  1)
    ends   = np.flatnonzero(d == -1)
    if starts.size == 0:
        _r8_note_fail(info, 'no_bright_runs', thr=float(thr), ref=float(reference))
        return (0, 0)

    if film_format == FILM_R8:
        r8, r8_diag = _r8_vertical(starts, ends, y0, y1, dy)
        if info is not None:
            info['r8_diag'] = r8_diag
            info['r8_diag_text'] = format_r8_diag(r8_diag)
        if r8 is None:
            sprocketCenter = dy // 2
            if info is not None:
                info.update(found=False, route='too small', center=int(sprocketCenter))
            return (0, 0)

        sprocketCenter = r8['center']
        vert_ok = True
        if info is not None:
            info.update(found=True, **r8)

        xShift = 0
        if horizontal:
            wroi = x1 - x0
            edge, hroute, hrows = None, 'none', None
            if vert_ok:
                upper = (r8['hole_upper_lo'], r8['hole_upper_hi'])
                lower = (r8['hole_lower_lo'], r8['hole_lower_hi'])
                edge, hroute, xShift, _, hx = _r8_right_hole_edge(
                    img, dx, x0, x1, reference, refFrac, hRef, wroi,
                    [upper, lower], hSearch)
                hrows = (r8['hole_upper_lo'], r8['hole_lower_hi'])
            if info is not None:
                info.update(edge=edge, hroute=hroute, hlimit=int(wroi), hrows=hrows)
                if hx is not None:
                    info.update(edge_upper=hx.get('edge_upper'), edge_lower=hx.get('edge_lower'),
                                edge_per_hole=hx.get('edge_per_hole'))
                    r8_diag['edge_per_hole'] = hx.get('edge_per_hole')
                if edge is None and hroute == 'none':
                    r8_diag['horizontal_fail'] = 'right_edge_not_found'
                    info['r8_diag_text'] = format_r8_diag(r8_diag)
        return (xShift, dy // 2 - sprocketCenter)

    k  = int(np.argmax(ends - starts))
    lo = starts[k] + y0
    hi = ends[k]   + y0
    sprocketSize = hi - lo

    nomPx  = int(nominalSize*dy)
    loBand = int((nominalSize - sizeTol)*dy)
    hiBand = int((nominalSize + sizeTol)*dy)

    gapPx = int(maxGap*dy)
    bridged = 0
    if gapPx > 0 and starts.size > 1:
        keep = (starts[1:] - ends[:-1]) > gapPx
        s2 = starts[np.concatenate(([True], keep))]
        e2 = ends[np.concatenate((keep, [True]))]
        k2 = int(np.argmax(e2 - s2))
        size2 = e2[k2] - s2[k2]
        if loBand < size2 < hiBand and (not (loBand < sprocketSize < hiBand)
                                        or abs(size2 - nomPx) < abs(sprocketSize - nomPx)):
            lo = s2[k2] + y0
            hi = e2[k2] + y0
            sprocketSize = hi - lo
            bridged = int(np.count_nonzero((starts >= s2[k2]) & (ends <= e2[k2]))) - 1

    if loBand < sprocketSize < hiBand:
        sprocketCenter = (lo + hi)//2
        route = 'clean'
    elif sprocketSize >= hiBand:
        sprocketCenter = hi - nomPx//2
        route = 'lower edge'
    else:
        sprocketCenter = dy//2
        sprocketSize   = 0
        route = 'too small'

    if info is not None:
        info.update(found=(route != 'too small'), route=route, lo=int(lo), hi=int(hi),
                    center=int(sprocketCenter), size=int(hi - lo), nominal=nomPx,
                    bridged=bridged)

    xShift = 0
    if horizontal:
        wroi   = x1 - x0
        edge   = None
        hroute = 'none'
        hrows  = None
        if sprocketSize > 0:
            rx1 = min(dx, x1 + int(round(hSearch*wroi)))
            ry  = max(2, min(int(round(hBand*wroi)), int(0.8*min(sprocketSize, nomPx))))
            ry0 = max(0,  sprocketCenter - ry//2)
            ry1 = min(dy, sprocketCenter + ry//2)
            hrows = (int(ry0), int(ry1))

            hstrip = img[ry0:ry1, x0:rx1]
            if hstrip.ndim == 3:
                hstrip = hstrip.mean(axis=2)
            hstrip = np.ascontiguousarray(hstrip.astype(np.float32))

            if hstrip.size:
                colmed = np.median(hstrip, axis=0)
                hthr   = refFrac * reference
                hmask  = colmed > hthr
                past   = np.flatnonzero(~hmask[wroi:])
                if past.size:
                    i = wroi + int(past[0])
                    a = float(colmed[i - 1]) if i > 0 else hthr
                    b = float(colmed[i])
                    frac = (a - hthr)/(a - b) if a > hthr and a > b else 1.0
                    edge   = round(x0 + (i - 1) + frac, 2)
                    hroute = 'found'
                    if hRef is None:
                        xShift = int(round(x1 - edge))
                    else:
                        off = float(hRef) - edge
                        if abs(off) > wroi:
                            hroute = 'discarded'
                        else:
                            xShift = int(round(off))
        if info is not None:
            info.update(edge=edge, hroute=hroute, hlimit=int(wroi), hrows=hrows)

    return (xShift, dy//2 - sprocketCenter)