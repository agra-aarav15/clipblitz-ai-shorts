"""Pipeline & encoder benchmark for ClipBlitz Studio.

Measures isolated 20s 1080p30 encoding (detected hardware encoder, libx264, stream
copy) and per-stage wall times on a real short pipeline job using an isolated temp
CB_DATA directory.

Run from the studio root:
    python scripts/bench_pipeline.py --video path/to/video.mp4
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
STUDIO = os.path.dirname(HERE)


def _wrap(timings, mod, name, key):
    orig = getattr(mod, name)

    def wrapped(*a, **kw):
        t0 = time.perf_counter()
        try:
            return orig(*a, **kw)
        finally:
            timings[key] = timings.get(key, 0.0) + (time.perf_counter() - t0)

    setattr(mod, name, wrapped)
    return orig


def bench_encoders(ffmpeg_tools, src, tmp_root):
    clip20 = os.path.join(tmp_root, "src20_1080p30.mp4")
    subprocess.run([
        ffmpeg_tools.ffmpeg(), "-y", "-v", "error",
        "-ss", "0", "-t", "20", "-i", src,
        "-map", "0:v:0", "-map", "0:a:0?",
        "-r", "30", "-s", "1920x1080",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18", "-pix_fmt", "yuv420p",
        "-c:a", "aac", clip20,
    ], check=True)
    detected = ffmpeg_tools.detect_video_encoder(refresh=True)
    print(f"Detected video encoder: {detected}", flush=True)

    # 1. Stream-copy plain trim
    copy_out = os.path.join(tmp_root, "trim_copy.mp4")
    t0 = time.perf_counter()
    ffmpeg_tools.cut_clip(clip20, 0.0, 20.0, copy_out, framing="copy",
                          grade=False, grain=False, vignette=False)
    t_copy = time.perf_counter() - t0
    print(f"  stream_copy (cut_clip copy): {t_copy:6.2f}s ({20.0 / max(t_copy, 1e-3):5.2f}x RT)", flush=True)

    # 2. Detected hardware encoder
    enc_name, v_args, pix = ffmpeg_tools.video_encoder_args(detected)
    hw_out = os.path.join(tmp_root, f"enc_{enc_name}.mp4")
    cmd = [ffmpeg_tools.ffmpeg(), "-y", "-v", "error", "-i", clip20]
    if pix != "yuv420p":
        cmd += ["-vf", f"format={pix}"]
    cmd += [*v_args, "-c:a", "aac", "-b:a", "160k", hw_out]
    t0 = time.perf_counter()
    subprocess.run(cmd, check=True)
    t_hw = time.perf_counter() - t0
    print(f"  {enc_name:26s}: {t_hw:6.2f}s ({20.0 / max(t_hw, 1e-3):5.2f}x RT)", flush=True)
    return detected, t_copy, t_hw


def bench_pipeline(src, top_n=1, offline=True):
    tmp_root = tempfile.mkdtemp(prefix="cb_bench_")
    os.environ["CB_DATA"] = os.path.join(tmp_root, "data")
    os.environ["CB_STT"] = "local"
    os.environ["CB_TOP_N"] = str(top_n)
    if offline:
        os.environ["CB_AI_KEY"] = ""
    sys.path.insert(0, STUDIO)

    from clipblitz import (argon, brains, captions, ffmpeg_tools,
                           pipeline, rights, stt, virality, vision)

    if offline:
        brains.brains = lambda: None

    try:
        enc, t_copy, t_hw = bench_encoders(ffmpeg_tools, src, tmp_root)
        timings = {}
        origs = [
            (ffmpeg_tools, "duration_of", _wrap(timings, ffmpeg_tools, "duration_of", "probe_decode")),
            (ffmpeg_tools, "extract_audio", _wrap(timings, ffmpeg_tools, "extract_audio", "extract_audio")),
            (ffmpeg_tools, "detect_active_area", _wrap(timings, ffmpeg_tools, "detect_active_area", "active_area")),
            (ffmpeg_tools, "loudness_profile", _wrap(timings, ffmpeg_tools, "loudness_profile", "loudness_profile")),
            (ffmpeg_tools, "laughter_regions", _wrap(timings, ffmpeg_tools, "laughter_regions", "laughter_regions")),
            (ffmpeg_tools, "scene_cuts", _wrap(timings, ffmpeg_tools, "scene_cuts", "scene_cuts")),
            (vision, "caption_band", _wrap(timings, vision, "caption_band", "caption_band")),
            (stt, "transcribe_cached", _wrap(timings, stt, "transcribe_cached", "transcription")),
            (argon, "rank", _wrap(timings, argon, "rank", "moment_detection")),
            (vision, "focus_path", _wrap(timings, vision, "focus_path", "cutting_vision")),
            (captions, "build_ass", _wrap(timings, captions, "build_ass", "captions_ass")),
            (ffmpeg_tools, "cut_clip", _wrap(timings, ffmpeg_tools, "cut_clip", "final_encode")),
            (ffmpeg_tools, "thumbnail", _wrap(timings, ffmpeg_tools, "thumbnail", "thumbnail")),
        ]
        jid = pipeline.new_job("bench_job", framing="focus", top_n=top_n)
        t0 = time.perf_counter()
        pipeline.process(jid, src)
        wall = time.perf_counter() - t0
        for mod, name, orig in origs:
            setattr(mod, name, orig)

        j = pipeline.job(jid)
        durs = [c.get("duration") for c in (j.get("clips") or [])]
        print(f"\nPipeline result: status={j['status']} clips={len(j['clips'])} clip_durs={durs} wall={wall:.2f}s encoder={enc}")
        for k, v in timings.items():
            print(f"  {k:20s}: {v:6.2f}s")
        return 0 if j["status"] == "done" else 1
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--top-n", type=int, default=1)
    ap.add_argument("--online", action="store_true")
    args = ap.parse_args()
    return bench_pipeline(args.video, top_n=args.top_n, offline=not args.online)


if __name__ == "__main__":
    sys.exit(main())
