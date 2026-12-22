"""Motion, beat-aware effects, and v3 kinetic caption tests - stdlib only.

Run from the studio root:   python scripts/test_motion.py
"""

import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
STUDIO = os.path.dirname(HERE)
sys.path.insert(0, STUDIO)

from clipblitz import captions, cinema, ffmpeg_tools, motion  # noqa: E402

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  - {detail}" if detail else ""))
    return ok


def _parse_ass_spans(path):
    spans = []
    for line in open(path, encoding="utf-8-sig"):
        if not line.startswith("Dialogue:"):
            continue
        parts = line.split(",", 3)
        def sec(t):
            h, m, rest = t.split(":")
            s, cs = rest.split(".")
            return int(h) * 3600 + int(m) * 60 + int(s) + int(cs) / 100
        spans.append((sec(parts[1]), sec(parts[2])))
    return spans


def test_beat_detection():
    # Quiet baseline (-28 dB) with three distinct +8 dB vocal/drum spikes.
    series = [(i * 0.5, -28.0) for i in range(36)]
    for idx in (6, 16, 26):
        series[idx] = (idx * 0.5, -18.0)
    beats = motion.beat_marks_from_energy(series, start=0.0, end=18.0, min_gap=1.8)
    check("motion: beat detector finds all three loudness spikes",
          len(beats) == 3 and abs(beats[0] - 3.0) < 0.1
          and abs(beats[1] - 8.0) < 0.1 and abs(beats[2] - 13.0) < 0.1,
          str(beats))
    check("motion: empty energy returns no beats",
          motion.beat_marks_from_energy([]) == [])


def test_beat_snap():
    segs = [{"start": 10.0, "end": 14.0, "text": "Hello world."}]
    s, e = motion.beat_snap(10.1, 25.2, [9.9, 10.2, 24.9], segs, 60.0, tol=0.6)
    check("motion: beat_snap aligns start/end without jumping past sentence",
          s == 10.2 and e == 24.9, f"{s}, {e}")


def test_motion_plan_and_zoom():
    plan = motion.motion_plan(16.0, beats=[3.1, 6.4, 10.2, 13.5],
                              shot_cuts=[6.3, 12.1], preset="dynamic", focus_y=0.38)
    kfs = plan["keyframes"]
    check("motion: opens immediately with hook zoom > 1.0",
          kfs[0][0] == 0.0 and kfs[0][1] > 1.05, str(kfs[:3]))
    check("motion: keyframes stay strictly ordered in time",
          all(kfs[i][0] < kfs[i + 1][0] for i in range(len(kfs) - 1)))
    check("motion: choreography includes anticipation (quad_in) and follow-through (quad_out)",
          any(e == "quad_in" for _, _, e in kfs)
          and any(e == "cubic_out" for _, _, e in kfs)
          and any(e == "quad_out" for _, _, e in kfs),
          str([e for _, _, e in kfs]))
    check("motion: shot-aligned cuts produce subtle exposure flashes",
          bool(plan["flashes"]), str(plan["flashes"]))
    expr = motion.zoom_expr(plan)
    check("motion: zoom_expr is bounded and uses escaped commas",
          "max(1\\,min(1.22" in expr and "on/30" in expr, expr[:120])
    off = motion.motion_plan(16.0, beats=[3.0, 6.0], preset="off")
    check("motion: 'off' preset produces flat 1.0 zoom",
          motion.zoom_expr(off) == "1.0000")


def test_ease_focus_x():
    path = [(0.0, 0.30), (2.0, 0.31), (4.0, 0.65), (6.0, 0.66)]
    expr = motion.ease_focus_x_expr(path, deadzone=0.025)
    check("motion: smoothstep easing is used for real pans",
          "3-2*" in expr and "iw*0.3000" in expr and "iw*0.6500" in expr, expr[:120])
    # Shot cut between 2.0 and 4.0 must snap, not slide.
    snap_expr = motion.ease_focus_x_expr(path, shot_cuts=[3.0], deadzone=0.025)
    check("motion: focus snaps cleanly on an internal shot cut",
          "if(lt(t\\,3.000)" in snap_expr and "3-2*" not in snap_expr, snap_expr[:140])
    # Tiny wobble stays static.
    jitter = motion.ease_focus_x_expr([(0.0, 0.50), (2.0, 0.51), (4.0, 0.495)], deadzone=0.025)
    check("motion: deadzone stops micro-jitter on static shots",
          "if(lt(t" not in jitter, jitter[:100])


def test_grade_and_audio_polish():
    g = motion.grade_filter(preset="crisp", vignette=True, cut_flashes=[3.2, 8.5])
    check("motion: crisp grade includes unsharp clarity and flash accent",
          "unsharp=" in g and "brightness=" in g and "vignette=" in g, g[:120])
    a = motion.audio_polish_filter(15.0)
    check("motion: audio polish uses fast highpass + compressor + limiter + short fade-in",
          "highpass=" in a and "acompressor=" in a and "alimiter=" in a and "d=0.04" in a, a)
    a_ln = motion.audio_polish_filter(15.0, exact_loudnorm=True)
    check("motion: optional exact_loudnorm resamples cleanly to 48kHz",
          "loudnorm=I=-14" in a_ln and "aresample=48000" in a_ln, a_ln)
    check("cinema: GRADE carries crisp clarity sharpen", "unsharp=" in cinema.GRADE)


def test_captions_v3():
    check("captions: exposes 10 presets", len(captions.PRESETS) == 10, str(len(captions.PRESETS)))
    with tempfile.TemporaryDirectory() as d:
        words = [
            {"word": "Escape", "start": 0.0, "end": 0.4},
            {"word": "100", "start": 0.4, "end": 0.7},
            {"word": "cops", "start": 0.65, "end": 1.0},  # slight overlap
            {"word": "now!", "start": 1.0, "end": 1.4},
            {"word": "Win", "start": 1.5, "end": 1.8},
            {"word": "$500,000.", "start": 1.8, "end": 2.4},
        ]
        for sid in captions.PRESETS:
            out = os.path.join(d, f"{sid}.ass")
            captions.build_ass(words, (0.0, 2.5), sid, 1.0, "bottom", out, beat_times=[0.4, 1.8])
            content = open(out, encoding="utf-8-sig").read()
            spans = _parse_ass_spans(out)
            no_ov = all(spans[i][1] <= spans[i + 1][0] + 1e-6 for i in range(len(spans) - 1))
            if not no_ov:
                check(f"captions: {sid} has no overlapping events", False, str(spans))
                return
            if sid in ("box", "pill"):
                # Style line field index 15 (0-based after 'Style: ') is BorderStyle
                style_line = next(l for l in content.splitlines() if l.startswith("Style:"))
                fields = style_line.split(",")
                check(f"captions: {sid} sets real BorderStyle=3",
                      fields[15] == "3", f"BorderStyle={fields[15]}")
            if sid == "pill":
                check("captions: pill avoids mid-line scale seams inside BorderStyle=3",
                      "\\fscx108" not in content and "\\r}" not in content)
            if sid == "wordpop":
                check("captions: wordpop uses WrapStyle: 0 and active-word highlight",
                      "WrapStyle: 0" in content and "\\c&H" in content and "100" in content)
        # Regression: overlapping Whisper word timings must never interleave chunks
        ov_words = [
            {"word": "chicane.", "start": 0.0, "end": 0.74},
            {"word": "Once", "start": 0.0, "end": 0.54},
            {"word": "again,", "start": 0.54, "end": 0.90},
        ]
        ov_out = os.path.join(d, "ov.ass")
        captions.build_ass(ov_words, (0.0, 1.2), "pill", 1.0, "bottom", ov_out)
        dlg = [l for l in open(ov_out, encoding="utf-8-sig") if l.startswith("Dialogue:")]
        check("captions: overlapping words keep monotonic chunk order",
              "CHICANE" in dlg[0] and "ONCE" in dlg[-1], dlg[0] if dlg else "")
        check("captions: all 10 presets emit non-overlapping events", True)


def test_srt_rollover():
    check("ffmpeg_tools: _srt_time rolls 1.9996s to 00:00:02,000",
          ffmpeg_tools._srt_time(1.9996) == "00:00:02,000",
          ffmpeg_tools._srt_time(1.9996))


def test_filtergraph_motion():
    simple = ffmpeg_tools._filtergraph(
        "focus", "a.ass", 15.0, grade_film=True, vignette=True,
        focus_path=[(0.0, 0.35), (7.0, 0.65)], beat_times=[3.0, 7.0, 11.0],
        shot_cuts=[7.0], motion_preset="dynamic",
    )[1]
    check("ffmpeg_tools: dynamic focus graph uses zoompan + unsharp + no black fade-in",
          "zoompan=" in simple and "unsharp=" in simple and "fade=t=in" not in simple,
          simple[:140])
    bar_fg, bar_vf = ffmpeg_tools._filtergraph(
        "focus", "a.ass", 15.0, grade_film=True, progress_bar=True,
        motion_preset="dynamic",
    )
    check("ffmpeg_tools: progress_bar adds top bar overlay complex graph",
          bool(bar_fg) and bar_vf is None and "overlay=" in bar_fg and "cb_bar" in bar_fg)
    lb_vf = ffmpeg_tools._filtergraph(
        "focus", None, 10.0, active=(0.0, 0.125, 1.0, 0.875),
    )[1]
    check("ffmpeg_tools: letterboxed active area crops out top/bottom bars",
          "ih*0.7500" in lb_vf and "ih*0.1250" in lb_vf, lb_vf[:140])


def main():
    for fn in (test_beat_detection, test_beat_snap, test_motion_plan_and_zoom,
               test_ease_focus_x, test_grade_and_audio_polish, test_captions_v3,
               test_srt_rollover, test_filtergraph_motion):
        fn()
    fails = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(fails)} passed, {len(fails)} failed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
