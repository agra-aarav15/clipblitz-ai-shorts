"""Beat-aware motion, easing, transitions, crisp grading, and audio polish.

Everything here is deterministic, pure stdlib (+ optional ffmpeg for standalone
beat detection), and tuned to stay fast on a 2 GB MX150 laptop using CPU libx264.

Core editing principles (Reels Factory bar):
- Instant frame-0 hook with crisp spring settle (no sleepy black fade-in).
- Beat-aware punch-ins with real anticipation (-2.5% coil), fast ease-out
  impact, and damped follow-through settle — spaced for rhythm, never chaotic.
- Single clear focal point per shot: deadzone hysteresis + smoothstep gimbal
  easing + clean snap-on-cut so the camera never slides across a hard cut.
- Subtle 2-frame transition exposure accents on strong cuts/beats.
- Crisp mobile-screen grade with lightweight 3x3 unsharp clarity.
- Broadcast -14 LUFS social audio polish (highpass, gentle punch compression,
  loudnorm, short anti-pop fades).
"""

import math
import re
import subprocess

from .config import ffmpeg


# ------------------------------------------------------------------ beat detection

def _median(vals):
    if not vals:
        return 0.0
    s = sorted(vals)
    n = len(s)
    mid = n // 2
    return s[mid] if n % 2 else 0.5 * (s[mid - 1] + s[mid])


def beat_marks_from_energy(energy_series, start=0.0, end=None, min_gap=1.8,
                           max_beats=10, min_rise_db=2.2):
    """Find strong audio onset / impact moments from an RMS loudness series.

    Uses positive loudness flux weighted by local prominence above a rolling
    baseline, so drum hits, vocal punches, crowd pops, and engine roars stand
    out without any extra ffmpeg decode or ML model.

    Returns clip-relative timestamps [t_rel, ...] sorted ascending.
    """
    if not energy_series:
        return []
    t0 = float(start)
    t1 = float(end) if end is not None else max(t for t, _ in energy_series)
    pts = [(float(t) - t0, float(db)) for t, db in energy_series
           if t0 - 0.5 <= float(t) <= t1 + 0.5 and float(db) > -80.0]
    if len(pts) < 4:
        return []

    dur = max(0.1, t1 - t0)
    dbs = [db for _, db in pts]
    baseline_global = _median(dbs)

    scored = []
    for i in range(1, len(pts)):
        t_rel, db = pts[i]
        if t_rel < 0.6 or t_rel > dur - 0.6:
            continue
        prev_db = pts[i - 1][1]
        rise = db - prev_db
        win = dbs[max(0, i - 6):min(len(dbs), i + 7)]
        local_med = _median(win)
        prom = db - local_med
        if rise >= min_rise_db or (prom >= 4.0 and db >= baseline_global + 1.5):
            # Prefer sharp rises that also sit above local loudness.
            score = max(0.0, rise) * 1.2 + max(0.0, prom) * 0.8
            scored.append((score, round(t_rel, 3)))

    if not scored:
        return []

    # Non-maximum suppression: strongest peaks first, respecting min_gap.
    scored.sort(key=lambda x: -x[0])
    picked = []
    for score, t_rel in scored:
        if all(abs(t_rel - p) >= min_gap for p in picked):
            picked.append(t_rel)
            if len(picked) >= max_beats:
                break
    return sorted(picked)


def detect_beats(src, start=0.0, end=None, min_gap=1.8, max_beats=10):
    """Lightweight standalone beat/onset detector for a clip window.

    Extracts mono loudness RMS over just [start, end] using ffmpeg astats
    (~0.2-0.5s on a 15s clip), returning clip-relative timestamps.
    """
    dur = (float(end) - float(start)) if end is not None else 0.0
    cmd = [ffmpeg(), "-hide_banner", "-nostats"]
    if start and start > 0:
        cmd += ["-ss", f"{max(0.0, float(start)):.3f}"]
    if dur > 0:
        cmd += ["-t", f"{dur:.3f}"]
    cmd += [
        "-i", src, "-vn",
        "-af", "highpass=f=80,lowpass=f=4500,astats=metadata=1:reset=12,"
               "ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-",
        "-f", "null", "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              errors="replace", timeout=45)
    except Exception:
        return []
    series, t = [], None
    for line in (proc.stdout or "").splitlines():
        m = re.search(r"pts_time:([\d.]+)", line)
        if m:
            t = float(m.group(1))
            continue
        m = re.search(r"RMS_level=(-?[\d.]+|-inf)", line)
        if m and t is not None:
            raw = m.group(1)
            db = -90.0 if raw == "-inf" else float(raw)
            series.append((t, db))
    return beat_marks_from_energy(series, start=0.0, end=(dur or None),
                                  min_gap=min_gap, max_beats=max_beats)


def beat_snap(start, end, beats, segments=None, duration=0.0,
              tol=0.6, min_len=12.0, max_len=70.0):
    """Gently align clip edges onto nearby audio beats without breaking sentences."""
    if not beats:
        return start, end
    sorted_beats = sorted(float(b) for b in beats)

    def nearest(t):
        best, bestd = None, 1e9
        for b in sorted_beats:
            d = abs(b - t)
            if d < bestd:
                best, bestd = b, d
        return (best, bestd) if bestd <= tol else (None, bestd)

    def sentence_start_after(t):
        for s in segments or []:
            if s.get("start", 0) >= t - 0.05:
                return float(s["start"])
        return None

    ns, ne = float(start), float(end)
    bs, _ = nearest(ns)
    if bs is not None and bs > ns:
        guard = sentence_start_after(ns)
        if guard is None or bs <= guard + 0.25:
            ns = bs
    be, _ = nearest(ne)
    if be is not None and abs(be - ne) <= tol:
        ne = be
    if duration:
        ne = min(ne, float(duration))
    if not (min_len <= ne - ns <= max_len):
        return start, end
    return round(ns, 2), round(ne, 2)


# ------------------------------------------------------------------ motion choreography

PRESETS = {
    "off": {"hook_zoom": 1.0, "punch_amp": 0.0, "hold": 1.0, "antic": 0.0,
            "flash": 0.0, "min_gap": 999.0, "max_punches": 0},
    "subtle": {"hook_zoom": 1.07, "punch_amp": 1.09, "hold": 1.03, "antic": 0.015,
               "flash": 0.04, "min_gap": 3.4, "max_punches": 4},
    "dynamic": {"hook_zoom": 1.12, "punch_amp": 1.14, "hold": 1.045, "antic": 0.025,
                "flash": 0.075, "min_gap": 2.3, "max_punches": 6},
    "punchy": {"hook_zoom": 1.15, "punch_amp": 1.18, "hold": 1.06, "antic": 0.03,
               "flash": 0.095, "min_gap": 1.9, "max_punches": 8},
}


def _select_punches(duration, beats, shot_cuts, min_gap, max_punches):
    """Pick clean, rhythmically spaced punch timestamps.

    Prefers real shot cuts that align with a beat, then strong scene cuts, then
    strong audio beats. Always leaves room at the opening (t < 1.1) and tail
    (t > dur - 0.8) so the hook settle and ending breathe cleanly.
    """
    dur = float(duration)
    if dur < 2.2 or max_punches <= 0:
        return []
    lo, hi = 1.15, max(1.2, dur - 0.85)
    cands = []
    beat_list = [float(b) for b in (beats or []) if lo <= float(b) <= hi]
    cut_list = [float(c) for c in (shot_cuts or []) if lo <= float(c) <= hi]

    for c in cut_list:
        aligned = any(abs(c - b) <= 0.45 for b in beat_list)
        cands.append((3.0 if aligned else 2.2, round(c, 3), "cut"))
    for b in beat_list:
        cands.append((1.5, round(b, 3), "beat"))

    # If the clip has neither detected cuts nor strong beats, add subtle
    # editorial cadence punches so long static shots never feel dead.
    if not cands and dur >= 5.0:
        step = max(3.6, min(5.0, dur / 3.2))
        t = 2.8
        while t <= hi and len(cands) < max_punches:
            cands.append((1.0, round(t, 3), "cadence"))
            t += step

    cands.sort(key=lambda x: (-x[0], x[1]))
    chosen = []
    for prio, t, kind in cands:
        if all(abs(t - p[0]) >= min_gap for p in chosen):
            chosen.append((t, kind))
            if len(chosen) >= max_punches:
                break
    return sorted(chosen, key=lambda x: x[0])


def motion_plan(duration, beats=None, shot_cuts=None, preset="dynamic",
                focus_y=0.40):
    """Build a continuous keyframe choreography with anticipation & follow-through.

    Returns dict:
        {
          "preset": str,
          "duration": float,
          "focus_y": float,           # vertical zoom anchor (0.38-0.44 for faces)
          "keyframes": [(t, z, ease), ...],  # C0-continuous zoom timeline
          "punches": [(t, kind), ...],       # chosen punch-in moments
          "flashes": [t, ...],               # subtle exposure accents at cuts/beats
          "flash_amp": float,
        }
    ease describes the segment FROM the previous keyframe TO this one:
      "linear" | "quad_in" (anticipation) | "cubic_out" (impact) |
      "quad_out" (follow-through settle) | "smooth" (gentle breathing drift)
    """
    p = PRESETS.get(preset or "dynamic", PRESETS["dynamic"])
    dur = max(0.5, float(duration or 0.0))
    fy = max(0.28, min(0.55, float(focus_y if focus_y is not None else 0.40)))
    if preset == "off" or p["punch_amp"] <= 1.0:
        return {
            "preset": "off", "duration": dur, "focus_y": fy,
            "keyframes": [(0.0, 1.0, "linear"), (round(dur, 3), 1.0, "linear")],
            "punches": [], "flashes": [], "flash_amp": 0.0,
        }

    punches = _select_punches(dur, beats, shot_cuts, p["min_gap"], p["max_punches"])
    kfs = [(0.0, round(p["hook_zoom"], 4), "linear")]
    # Opening hook spring settle: crisp impact release with slight overshoot feel.
    hook_end = min(0.42, dur * 0.25)
    kfs.append((round(hook_end, 3), 1.0, "cubic_out"))

    flashes = []
    zoomed_state = False
    for idx, (tp, kind) in enumerate(punches):
        prev_t, prev_z, _ = kfs[-1]
        antic_t = max(prev_t + 0.05, tp - 0.085)
        impact_t = min(dur - 0.25, tp + 0.11)
        settle_t = min(dur - 0.05, tp + 0.38)
        if antic_t >= impact_t or impact_t >= settle_t:
            continue

        # Alternate between punch-in energy and clean pull-back resets so
        # viewers feel dynamic shot variety without staying perpetually cropped.
        if not zoomed_state:
            amp = p["punch_amp"] + (0.015 if kind == "cut" else 0.0)
            antic_z = max(1.0, prev_z - p["antic"])
            hold_z = p["hold"] + (0.015 if (idx % 2 == 0) else 0.0)
            if antic_t > prev_t + 0.18:
                # Subtle living push-in before coiling back.
                drift_z = min(1.03, prev_z + 0.022)
                kfs.append((round(antic_t, 3), round(drift_z, 4), "smooth"))
                kfs.append((round(tp, 3), round(max(1.0, drift_z - p["antic"]), 4), "quad_in"))
            else:
                kfs.append((round(tp, 3), round(antic_z, 4), "quad_in"))
            kfs.append((round(impact_t, 3), round(amp, 4), "cubic_out"))
            kfs.append((round(settle_t, 3), round(hold_z, 4), "quad_out"))
            zoomed_state = True
            if kind == "cut" or idx == 0 or idx % 2 == 0:
                flashes.append(round(tp, 3))
        else:
            # Quick punch peak on the beat followed by crisp wide-shot release.
            antic_z = min(1.20, prev_z + p["antic"] * 0.75)
            reset_z = 1.015 if (idx < len(punches) - 1) else 1.0
            kfs.append((round(max(prev_t + 0.05, tp - 0.07), 3), round(prev_z, 4), "smooth"))
            kfs.append((round(tp, 3), round(antic_z, 4), "quad_in"))
            kfs.append((round(impact_t, 3), round(max(1.0, reset_z - 0.012), 4), "cubic_out"))
            kfs.append((round(settle_t, 3), round(reset_z, 4), "quad_out"))
            zoomed_state = False
            if kind == "cut":
                flashes.append(round(tp, 3))

    # Closing gentle drift toward a clean composed finish.
    last_t, last_z, _ = kfs[-1]
    if dur > last_t + 0.15:
        end_z = min(1.06, last_z + 0.025) if last_z < 1.03 else max(1.01, last_z - 0.015)
        kfs.append((round(dur, 3), round(end_z, 4), "smooth"))

    # Guarantee strictly increasing timestamps.
    clean = [kfs[0]]
    for t, z, ease in kfs[1:]:
        if t > clean[-1][0] + 0.005:
            clean.append((t, z, ease))

    # Cap flashes so edits stay crisp, never stroby.
    dedup_flashes = []
    for ft in sorted(flashes):
        if not dedup_flashes or ft - dedup_flashes[-1] >= 2.2:
            dedup_flashes.append(ft)

    return {
        "preset": preset,
        "duration": round(dur, 3),
        "focus_y": round(fy, 4),
        "keyframes": clean,
        "punches": punches,
        "flashes": dedup_flashes[:5],
        "flash_amp": p["flash"],
    }


def _ease_expr(u, ease):
    """FFmpeg-safe easing expression for normalized u in [0, 1] (escaped commas)."""
    if ease == "quad_in":
        return f"(({u})*({u}))"
    if ease == "cubic_out":
        inv = f"(1-({u}))"
        return f"(1-{inv}*{inv}*{inv})"
    if ease == "quad_out":
        inv = f"(1-({u}))"
        return f"(1-{inv}*{inv})"
    if ease == "smooth":
        return f"(({u})*({u})*(3-2*({u})))"
    return f"({u})"


def zoom_expr(plan, time_var="on/30"):
    """Compile a motion_plan into a compact, zero-jitter FFmpeg zoom expression.

    Uses `time_var='on/30'` for zoompan (30 fps d=1) so timestamps strictly match
    output frame timing regardless of source VFR/B-frames. Commas are escaped for
    FFmpeg's filtergraph parser.
    """
    kfs = (plan or {}).get("keyframes") or []
    if len(kfs) < 2:
        return "1"
    z_vals = [z for _, z, _ in kfs]
    if max(z_vals) - min(z_vals) < 0.002:
        return f"{z_vals[0]:.4f}"

    expr = f"{kfs[-1][1]:.4f}"
    for (t0, z0, _), (t1, z1, ease) in reversed(list(zip(kfs, kfs[1:]))):
        dt = t1 - t0
        if dt <= 0.001:
            continue
        if abs(z1 - z0) < 0.001:
            seg = f"{z0:.4f}"
        else:
            u = f"(({time_var}-{t0:.3f})/{dt:.3f})"
            eu = _ease_expr(u, ease)
            seg = f"({z0:.4f}+{z1 - z0:.4f}*{eu})"
        expr = f"if(lt({time_var}\\,{t1:.3f})\\,{seg}\\,{expr})"
    return f"max(1\\,min(1.22\\,{expr}))"


def flash_brightness_expr(flashes, amp=0.075, decay=0.11, base=-0.006):
    """Build a crisp micro-exposure lift expression for cut/beat accents.

    Decays smoothly to `base` in `decay` seconds — tactile edit punch without
    strobing or clipping highlights.
    """
    if not flashes or amp <= 0.005:
        return None
    terms = []
    for ft in flashes[:5]:
        t = float(ft)
        # Triangle-like fast rise (0.02s) + smooth decay (decay s)
        terms.append(
            f"if(between(t\\,{t:.3f}\\,{t + decay:.3f})\\,"
            f"{amp:.4f}*pow(1-(t-{t:.3f})/{decay:.3f}\\,1.8)\\,0)"
        )
    return f"{base:.4f}+" + "+".join(terms)


# ------------------------------------------------------------------ focus easing

def ease_focus_x_expr(path, active=None, shot_cuts=None, deadzone=0.025):
    """Upgrade linear focus panning to deadzone-stabilized smoothstep gimbal motion.

    - Deadzone hysteresis ignores micro-jitter (< 2.5% frame width).
    - Smoothstep easing (u*u*(3-2*u)) removes robotic constant-velocity kinks.
    - When a real shot cut sits between two samples, snaps cleanly onto the new
      shot's focal point instead of awkwardly panning across the cut.
    - Clamps inside `active` (pillarbox/letterbox picture rect) when supplied.
    """
    if not path:
        return None
    lo, hi = (0.0, 1.0)
    if active:
        lo = max(0.0, min(1.0, float(active[0])))
        hi = min(1.0, float(active[2]))

    def clamp_x(frac):
        desired = f"iw*{float(frac):.4f}-ih*9/32"
        if active and hi > lo:
            left, right = f"iw*{lo:.4f}", f"iw*{hi:.4f}-ih*9/16"
            return (f"if(gt({left}\\,{right})\\,"
                    f"max(0\\,min(iw-ih*9/16\\,iw*{(lo + hi) / 2:.4f}-ih*9/32))\\,"
                    f"max({left}\\,min({right}\\,{desired})))")
        return f"max(0\\,min(iw-ih*9/16\\,{desired}))"

    fracs = [float(f) for _, f in path]
    if max(fracs) - min(fracs) <= deadzone:
        return clamp_x(sum(fracs) / len(fracs))

    # Apply deadzone hysteresis so tiny breathing/sway never moves the crop.
    compact = [(float(path[0][0]), float(path[0][1]))]
    for t, f in path[1:-1]:
        if abs(float(f) - compact[-1][1]) > deadzone:
            compact.append((float(t), float(f)))
    if len(path) > 1:
        lt, lf = float(path[-1][0]), float(path[-1][1])
        if abs(lf - compact[-1][1]) <= deadzone:
            compact.append((lt, compact[-1][1]))
        else:
            compact.append((lt, lf))

    cuts = sorted(float(c) for c in (shot_cuts or []))
    expr = clamp_x(compact[-1][1])
    for (t0, f0), (t1, f1) in reversed(list(zip(compact, compact[1:]))):
        dt = t1 - t0
        if dt <= 0.001:
            continue
        if abs(f1 - f0) < 0.002:
            seg = clamp_x(f0)
        else:
            cut_in = next((c for c in cuts if t0 + 0.05 < c < t1 - 0.05), None)
            if cut_in is not None:
                # Hard snap on the real shot boundary — never slide across a cut.
                seg = f"if(lt(t\\,{cut_in:.3f})\\,{clamp_x(f0)}\\,{clamp_x(f1)})"
            else:
                u = f"((t-{t0:.3f})/{dt:.3f})"
                ease = f"(({u})*({u})*(3-2*({u})))"
                seg = f"({clamp_x(f0)}+({clamp_x(f1)}-{clamp_x(f0)})*{ease})"
        expr = f"if(lt(t\\,{t1:.3f})\\,{seg}\\,{expr})"
    return expr


# ------------------------------------------------------------------ crisp grade & audio

def grade_filter(preset="crisp", vignette=True, grain=False, cut_flashes=None,
                 flash_amp=0.075):
    """Crisp mobile-screen grade tuned for phone OLEDs and MX150 CPU speed.

    Replaces the flat/dim legacy grade with rich contrast, natural lively color,
    a fast 3x3 clarity sharpen, soft vignette, and optional 2-frame transition
    exposure accents on key cuts/beats.
    """
    if preset == "cinema":
        base = ("eq=contrast=1.11:brightness=-0.008:saturation=1.02:gamma=0.97,"
                "curves=r='0/0.012 0.5/0.525 1/0.985':"
                "g='0/0.012 0.5/0.520 1/0.982':"
                "b='0/0.022 0.5/0.510 1/0.968',"
                "unsharp=3:3:0.38:3:3:0.0")
    else:  # crisp default
        base = ("eq=contrast=1.10:brightness=-0.006:saturation=1.08:gamma=0.98,"
                "curves=r='0/0.010 0.5/0.525 1/0.990':"
                "g='0/0.010 0.5/0.520 1/0.988':"
                "b='0/0.016 0.5/0.512 1/0.980',"
                "unsharp=3:3:0.45:3:3:0.0")

    parts = [base]
    b_expr = flash_brightness_expr(cut_flashes, amp=flash_amp, decay=0.11, base=0.0)
    if b_expr:
        parts.append(f"eq=brightness='{b_expr}':eval=frame")
    if vignette:
        parts.append("vignette=PI/4.8")
    if grain:
        parts.append("noise=alls=5:allf=t+u")
    return ",".join(parts)


def audio_polish_filter(duration, punch=True, exact_loudnorm=False):
    """Broadcast short-form audio chain targeting -14 LUFS social loudness.

    Uses a fast native-rate highpass + speech-forward compressor + true-peak
    limiter by default (near-zero CPU overhead on MX150, keeps 48 kHz AAC
    instead of loudnorm's slow 192 kHz internal upsample). Set
    exact_loudnorm=True to opt into single-pass EBU R128 loudnorm.
    """
    dur = max(0.2, float(duration or 0.0))
    fade_out_st = max(0.0, dur - 0.16)
    parts = ["highpass=f=70"]
    if punch:
        parts.append("acompressor=threshold=-20dB:ratio=3.2:attack=6:release=95:makeup=3.2dB")
    if exact_loudnorm:
        parts.append("loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000")
    else:
        parts.append("alimiter=limit=0.89:attack=4:release=50:level=disabled")
    parts.append(f"afade=t=in:st=0:d=0.04,afade=t=out:st={fade_out_st:.2f}:d=0.16")
    return ",".join(parts)
