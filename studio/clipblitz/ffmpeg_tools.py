"""ffmpeg wrappers: probing, audio extraction, speech detection, 9:16 cutting, demo video."""

import json
import math
import os
import re
import subprocess
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from .config import ffmpeg, ffprobe
from . import cinema, motion

_PROBE_LOCK = threading.Lock()
_PROBE_CACHE = {}
_ENC_LOCK = threading.Lock()
_ENCODER_CACHE = None


def _file_sig(path):
    try:
        st = os.stat(path)
        return (os.path.abspath(path), st.st_size, int(st.st_mtime_ns))
    except OSError:
        return None


def probe_info(path):
    """Single cached ffprobe call returning {format, streams} for path."""
    sig = _file_sig(path)
    if sig is not None:
        with _PROBE_LOCK:
            hit = _PROBE_CACHE.get(sig)
        if hit is not None:
            return hit
    out = run([ffprobe(), "-v", "error", "-print_format", "json",
               "-show_format", "-show_streams", path]).stdout
    data = json.loads(out)
    if sig is not None:
        with _PROBE_LOCK:
            if len(_PROBE_CACHE) > 128:
                _PROBE_CACHE.clear()
            _PROBE_CACHE[sig] = data
    return data


def _available_encoders():
    try:
        proc = subprocess.run(
            [ffmpeg(), "-hide_banner", "-encoders"],
            capture_output=True, text=True, errors="replace", timeout=15,
        )
        return set(re.findall(r"^\s*V\S*\s+([A-Za-z0-9_]+)", proc.stdout or "", re.M))
    except Exception:
        return set()


def _probe_encoder(enc):
    """Verify an encoder actually opens on this machine (e.g., MX150 lacks NVENC)."""
    pix = "nv12" if enc == "h264_qsv" else "yuv420p"
    cmd = [ffmpeg(), "-y", "-v", "error",
           "-f", "lavfi", "-i", "color=c=black:s=64x64:d=0.1:r=10",
           "-pix_fmt", pix, "-c:v", enc]
    if enc == "h264_qsv":
        cmd += ["-preset", "faster", "-global_quality", "20", "-look_ahead", "0"]
    elif enc == "h264_nvenc":
        cmd += ["-preset", "p4", "-cq", "20"]
    elif enc == "h264_mf":
        cmd += ["-rate_control", "quality", "-quality", "80"]
    cmd += ["-f", "null", "-"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=15)
        return proc.returncode == 0
    except Exception:
        return False


def detect_video_encoder(refresh=False):
    """Return the fastest working H.264 encoder on this host (cached)."""
    global _ENCODER_CACHE
    pref = (os.environ.get("CB_ENCODER") or "auto").strip().lower()
    alias = {
        "nvenc": "h264_nvenc", "qsv": "h264_qsv",
        "videotoolbox": "h264_videotoolbox", "mf": "h264_mf",
        "x264": "libx264", "cpu": "libx264",
    }
    if pref != "auto":
        return alias.get(pref, pref)
    with _ENC_LOCK:
        if _ENCODER_CACHE and not refresh:
            return _ENCODER_CACHE
        avail = _available_encoders()
        chosen = "libx264"
        for cand in ("h264_nvenc", "h264_videotoolbox"):
            if cand in avail and _probe_encoder(cand):
                chosen = cand
                break
        _ENCODER_CACHE = chosen
        return chosen


def video_encoder_args(enc=None):
    """Return (encoder_name, ffmpeg_args, required_pix_fmt) quality-matched to CRF 19."""
    enc = enc or detect_video_encoder()
    if enc == "h264_nvenc":
        return enc, ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr",
                     "-cq", "19", "-b:v", "0", "-profile:v", "high"], "yuv420p"
    if enc == "h264_qsv":
        return enc, ["-c:v", "h264_qsv", "-preset", "faster",
                     "-global_quality", "19", "-look_ahead", "0",
                     "-profile:v", "high"], "nv12"
    if enc == "h264_videotoolbox":
        return enc, ["-c:v", "h264_videotoolbox", "-q:v", "65"], "yuv420p"
    if enc == "h264_mf":
        return enc, ["-c:v", "h264_mf", "-rate_control", "quality",
                     "-quality", "80"], "yuv420p"
    preset = (os.environ.get("CB_X264_PRESET") or "veryfast").strip()
    return "libx264", ["-c:v", "libx264", "-preset", preset, "-crf", "19",
                       "-profile:v", "high"], "yuv420p"


def run(args, timeout=900, cwd=None):
    try:
        proc = subprocess.run([str(a) for a in args], capture_output=True, text=True,
                              errors="replace",  # tool output can carry any byte (smart quotes etc.)
                              timeout=timeout, cwd=cwd)
    except subprocess.TimeoutExpired as e:
        tail = (e.stderr or "")
        if isinstance(tail, bytes):
            tail = tail.decode("utf-8", "replace")
        raise RuntimeError(
            f"ffmpeg timed out after {timeout}s while encoding this clip. "
            f"The source is long or runs at a high frame rate; try a shorter clip. "
            f"{tail[-300:]}") from None
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed ({proc.returncode}): {proc.stderr[-500:]}")
    return proc


def available():
    try:
        run([ffmpeg(), "-version"], timeout=20)
        return True
    except Exception:
        return False


def duration_of(path):
    try:
        return float(probe_info(path)["format"]["duration"])
    except (KeyError, ValueError, TypeError):
        raise RuntimeError(
            "This file can't be read as a video. If it's a download, it's probably "
            "incomplete (the MP4 index is missing) — re-download it and try again."
        )


def is_readable(path):
    try:
        duration_of(path)
        return True
    except Exception:
        return False


def extract_audio(video, wav):
    run([ffmpeg(), "-y", "-i", video, "-vn", "-ac", "1", "-ar", "16000", wav], timeout=600)


def speech_segments(wav):
    """Detect speech blocks by inverting silence detection (works fully offline)."""
    proc = subprocess.run(
        [ffmpeg(), "-i", wav, "-af", "silencedetect=noise=-35dB:d=0.6", "-f", "null", "-"],
        capture_output=True, text=True, timeout=600,
    )
    text = proc.stderr
    starts = [float(m) for m in re.findall(r"silence_start: ([\d.]+)", text)]
    ends = [float(m) for m in re.findall(r"silence_end: ([\d.]+)", text)]
    total = duration_of(wav)

    # invert silences into speech segments
    silences = list(zip(starts, [e for e in ends]))
    segments, cursor = [], 0.0
    for s, e in silences:
        if s - cursor > 1.0:
            segments.append({"start": round(cursor, 2), "end": round(s, 2)})
        cursor = e
    if total - cursor > 1.0:
        segments.append({"start": round(cursor, 2), "end": round(total, 2)})
    return segments or [{"start": 0.0, "end": round(total, 2)}]


def _video_codec(video):
    try:
        streams = probe_info(video).get("streams") or []
        for st in streams:
            if st.get("codec_type") == "video":
                return str(st.get("codec_name") or "").lower()
    except Exception:
        pass
    try:
        proc = subprocess.run(
            [ffprobe(), "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=codec_name", "-of", "csv=p=0", video],
            capture_output=True, text=True, timeout=20)
        return proc.stdout.strip().splitlines()[0].lower()
    except (OSError, IndexError, subprocess.SubprocessError):
        return ""


def _keyframe_marks(video):
    """Real decoder keyframe timestamps, read from the container in milliseconds.

    Encoders put keyframes on scene changes, so they are a usable edit-point proxy.
    This is the only fast path on codecs whose decoder ignores -skip_frame nokey:
    a 50 fps AV1 source decoded every frame for 16 minutes before this existed."""
    try:
        proc = subprocess.run(
            [ffprobe(), "-v", "error", "-select_streams", "v:0", "-show_entries",
             "packet=pts_time,flags", "-of", "csv=p=0", video],
            capture_output=True, text=True, errors="replace", timeout=90)
    except (OSError, subprocess.SubprocessError):
        return []
    marks = []
    for line in proc.stdout.splitlines():
        parts = line.strip().split(",")
        if len(parts) < 2 or "K" not in parts[1].upper():
            continue
        try:
            t = float(parts[0])
        except ValueError:
            continue
        if t > 0.5:
            marks.append(round(t, 3))
    return sorted(set(marks))


def scene_cuts(video, threshold=0.30):
    """Camera/scene change timestamps — the visual second pair of eyes. Peaks in
    cut-rate coincide with action (battles, goals, reveals) even when the transcript
    is sparse commentary. Returns sorted [t, ...].

    AV1/VP9 decoding ignores -skip_frame nokey in the bundled build, so those codecs
    use the container's real keyframe marks instead of a full decode. Other codecs
    keep the scene-diff scan, capped so one slow file cannot stall a job for 15
    minutes; on timeout the keyframes are the fallback, not an empty list."""
    if _video_codec(video) in ("av1", "vp9"):
        marks = _keyframe_marks(video)
        if marks:
            return marks
    try:
        proc = subprocess.run(
            [ffmpeg(), "-skip_frame", "nokey", "-i", video, "-vf",
             f"scale=320:-2,select='gt(scene,{max(0.10, float(threshold) * 0.4)})',metadata=print:file=-",
             "-an", "-sn", "-f", "null", "-"],
            capture_output=True, text=True, errors="replace", timeout=240)
        return sorted(float(m) for m in re.findall(r"pts_time:([\d.]+)", proc.stdout))
    except Exception:
        return _keyframe_marks(video)


def _video_size(path):
    try:
        streams = probe_info(path).get("streams") or []
        for st in streams:
            if st.get("codec_type") == "video" and st.get("width") and st.get("height"):
                return int(st["width"]), int(st["height"])
    except Exception:
        pass
    try:
        proc = subprocess.run(
            [ffprobe(), "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=width,height", "-of", "csv=p=0:s=x", path],
            capture_output=True, text=True, timeout=20)
        w, h = (int(v) for v in proc.stdout.strip().split("x")[:2])
        return w, h
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0, 0


def detect_active_area(video, samples=4, seconds=2.0):
    """Measure the real picture rectangle inside a pillarboxed/letterboxed source.

    Returns (left, top, right, bottom) as fractions of the frame, or None when the
    source already uses the full frame. cropdetect on a few short samples; the most
    common rectangle wins because a single dark shot can report a false border.
    A crop is only trusted when it is plausible (>=50% of the frame).
    """
    sw, sh = _video_size(video)
    if not sw or not sh:
        return None
    try:
        dur = duration_of(video)
    except Exception:
        dur = 0.0
    if dur <= 0:
        return None
    def _sample(frac):
        off = max(0.0, dur * frac - seconds / 2)
        try:
            proc = subprocess.run(
                [ffmpeg(), "-hide_banner", "-nostats", "-ss", f"{off:.2f}",
                 "-t", f"{seconds:.1f}", "-i", video,
                 "-vf", "cropdetect=24:2:0", "-an", "-sn", "-f", "null", "-"],
                capture_output=True, text=True, errors="replace", timeout=90)
        except (OSError, subprocess.SubprocessError):
            return None
        hits = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", proc.stderr)
        return tuple(int(v) for v in hits[-1]) if hits else None

    with ThreadPoolExecutor(max_workers=4) as ex:
        found = [r for r in ex.map(_sample, (0.08, 0.30, 0.55, 0.80)) if r]
    if not found:
        return None
    w, h, x, y = Counter(found).most_common(1)[0][0]
    if w <= 0 or h <= 0 or w < sw * 0.5 or h < sh * 0.5:
        return None
    if x < 0 or y < 0 or x + w > sw + 1 or y + h > sh + 1:
        return None
    if w >= sw * 0.995 and h >= sh * 0.995:
        return None
    left, top = x / float(sw), y / float(sh)
    right, bottom = (x + w) / float(sw), (y + h) / float(sh)
    hbar = left >= 0.015 or right <= 0.985
    vbar = top >= 0.015 or bottom <= 0.985
    # Only a centred pillarbox or letterbox may be treated as a bar. A dark studio
    # background is also "black" to cropdetect (the Raj Shamani set reports a 36%
    # left band and a 20% top band); cropping that away would delete the subject.
    # Require one axis only and near-symmetry, otherwise keep the full frame.
    if hbar and not vbar:
        if abs(left - (1.0 - right)) > 0.02:
            return None
    elif vbar and not hbar:
        if abs(top - (1.0 - bottom)) > 0.02:
            return None
    else:
        return None
    return (round(left, 4), round(top, 4), round(right, 4), round(bottom, 4))


def loudness_profile(wav, bucket=0.5):
    """Per-bucket RMS loudness (dBFS) for the virality engine's energy factor.
    Returns (series, mean_db): series is a list of (t_mid, rms_db) samples."""
    proc = subprocess.run(
        [ffmpeg(), "-i", wav, "-af",
         f"astats=metadata=1:reset={max(1, int(bucket * 64))},"
         "ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-",
         "-f", "null", "-"],
        capture_output=True, text=True, timeout=900,
    )
    series, t = [], None
    for line in proc.stdout.splitlines():
        m = re.search(r"pts_time:([\d.]+)", line)
        if m:
            t = float(m.group(1))
            continue
        m = re.search(r"RMS_level=(-?[\d.]+|-inf)", line)
        if m and t is not None:
            raw = m.group(1)
            db = -90.0 if raw == "-inf" else float(raw)
            series.append((t, db))
    mean_db = sum(db for _, db in series) / len(series) if series else -30.0
    return series, mean_db


def _srt_time(t):
    total_ms = max(0, int(round(float(t) * 1000)))
    s, ms = divmod(total_ms, 1000)
    return f"{s // 3600:02}:{(s % 3600) // 60:02}:{s % 60:02},{ms:03}"


def write_srt(path, entries):
    """entries: [{start, end, text}] — times relative to the clip."""
    with open(path, "w", encoding="utf-8") as f:
        for i, e in enumerate(entries, 1):
            f.write(f"{i}\n{_srt_time(e['start'])} --> {_srt_time(e['end'])}\n{e['text']}\n\n")


STYLE = "force_style='Fontsize=13,Bold=1,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=2,MarginV=48'"


def _video_stream_index(src):
    """Pick the real moving video stream, not a cover-art still in stream 0."""
    try:
        streams = [st for st in (probe_info(src).get("streams") or [])
                   if st.get("codec_type") == "video"]
        if not streams:
            return 0
        best, best_score = 0, -1
        for st in streams:
            idx = int(st.get("index", 0))
            try:
                frames = int(st.get("nb_frames") or 0)
            except (TypeError, ValueError):
                frames = 0
            try:
                dur = float(st.get("duration") or 0)
            except (TypeError, ValueError):
                dur = 0.0
            codec = str(st.get("codec_name") or "").lower()
            score = (1 if frames > 1 else 0) + (1 if dur > 0.1 else 0) + \
                    (1 if codec not in ("mjpeg", "png", "bmp") else 0)
            if score > best_score:
                best, best_score = idx, score
        return best
    except Exception:
        return 0


def _focus_x_expr(path, active=None, shot_cuts=None):
    """Build a gimbal-eased per-frame crop-x expression from [(t, centre_fraction), ...].

    Uses deadzone hysteresis, smoothstep ease-in-out between true pans, and snaps
    cleanly on real shot cuts instead of sliding across a camera change.
    """
    return motion.ease_focus_x_expr(path, active=active, shot_cuts=shot_cuts)


def _filtergraph(framing, sub_name, dur=0.0, grade_film=False, grain=False, ratio="9:16",
                 crop_x=None, vignette=True, auto_zoom=False, focus_path=None,
                 vsrc="0:v", active=None, beat_times=None, shot_cuts=None,
                 focus_y=0.40, motion_preset=None, progress_bar=False):
    """Vertical reframing filter chains with beat-aware motion & Reels Factory polish.

    'focus' is a full-height 9:16 crop that follows the subject; 'blur' fits the
    whole frame on a fast blurred background; crop variants cut to 9:16 with a
    fixed focus. When motion_preset is set (or auto_zoom=True), applies crisp
    beat-aware punch-ins with anticipation & follow-through plus subtle 2-frame
    exposure accents on cuts/beats, and opens immediately on frame 0 (no sleepy
    black fade-in killing the hook).
    """
    lo, hi = (0.0, 1.0)
    top_f, bot_f = (0.0, 1.0)
    if active:
        lo, hi = max(0.0, min(1.0, float(active[0]))), min(1.0, float(active[2]))
        top_f, bot_f = max(0.0, min(1.0, float(active[1]))), min(1.0, float(active[3]))
    safe_frac = max(0.01, hi - lo)
    safe_v = max(0.01, bot_f - top_f)
    has_vbar = bool(active and (top_f >= 0.015 or bot_f <= 0.985))

    def fixed_x(value):
        value = max(0, int(value))
        if not active:
            return f"min({value}\\,iw-ow)"
        left, right = f"iw*{lo:.4f}", f"iw*{hi:.4f}-ow"
        return (f"if(gt({left}\\,{right})\\,"
                f"max(0\\,min(iw-ow\\,iw*{(lo + hi) / 2:.4f}-ow/2))\\,"
                f"max({left}\\,min({right}\\,{value})))")

    eff_preset = motion_preset or ("dynamic" if auto_zoom else "off")
    has_motion = eff_preset != "off" and dur >= 1.5
    plan = (motion.motion_plan(dur, beats=beat_times, shot_cuts=shot_cuts,
                               preset=eff_preset, focus_y=focus_y)
            if has_motion else None)

    # Instant frame-0 hook when motion choreography is active; short soft fade otherwise.
    fv_in = "" if has_motion else "fade=t=in:st=0:d=0.14,"
    fv_out = f"fade=t=out:st={max(0.0, dur - 0.12):.2f}:d=0.12"
    sub = f",subtitles={sub_name}" if sub_name else ""
    if grade_film:
        flashes = plan["flashes"] if plan else None
        f_amp = plan["flash_amp"] if plan else 0.0
        grade = "," + motion.grade_filter(
            preset="crisp", vignette=vignette, grain=grain,
            cut_flashes=flashes, flash_amp=f_amp)
    else:
        grade = ""

    W, H = cinema.ratio_size(ratio)
    if plan and plan["punches"] or (plan and len(plan["keyframes"]) >= 2 and eff_preset != "off"):
        z_expr = motion.zoom_expr(plan, time_var="on/30")
        fy = plan["focus_y"]
        zoom = (f",zoompan=z='{z_expr}':"
                f"x='max(0\\,min(iw-iw/zoom\\,iw/2-iw/zoom/2))':"
                f"y='max(0\\,min(ih-ih/zoom\\,ih*{fy:.4f}-ih/zoom/2))':"
                f"d=1:s={W}x{H}:fps=30")
    else:
        zoom = ""

    # Optional sleek 5px top retention progress bar (near-zero CPU via overlay).
    use_bar = bool(progress_bar and dur >= 1.5)
    bar_h = 6
    if has_vbar:
        crop_h_expr = f"ih*{safe_v:.4f}"
        crop_y_expr = f"ih*{top_f:.4f}"
        active_w = f"min(iw*{safe_frac:.4f}\\,ih*{safe_v:.4f}*9/16)"
    else:
        crop_h_expr = "min(ih\\,iw*16/9)"
        crop_y_expr = "(ih-oh)/2"
        active_w = f"min(iw*{safe_frac:.4f}\\,ih*9/16)" if active else "min(iw\\,ih*9/16)"

    def _finish_simple(base_vf):
        tail = f"scale={W}:{H}:flags=bicubic{zoom},{fv_in}{fv_out}{grade}{sub}"
        if not use_bar:
            return None, f"{base_vf},{tail}"
        chain = (
            f"[{vsrc}]setpts=PTS-STARTPTS,{base_vf},{tail}[cb_main];"
            f"color=c=#B6FF3C@0.90:s={W}x{bar_h}:d={max(0.5, dur):.2f}:r=30[cb_bar];"
            f"[cb_main][cb_bar]overlay=x='-w+w*min(1\\,t/{max(0.1, dur):.3f})':y=0:shortest=1[v]"
        )
        return chain, None

    if framing == "crop-left":
        x = f"iw*{lo:.4f}" if active else "0"
        return _finish_simple(f"fps=30,crop=w={active_w}:h={crop_h_expr}:x={x}:y={crop_y_expr}")
    if framing == "crop-right":
        x = f"iw*{hi:.4f}-ow" if active else "iw-ow"
        return _finish_simple(f"fps=30,crop=w={active_w}:h={crop_h_expr}:x={x}:y={crop_y_expr}")
    if framing in ("crop", "auto"):
        if framing == "auto" and focus_path:
            x = _focus_x_expr(focus_path, active, shot_cuts=shot_cuts)
        else:
            x = ("(iw-ow)/2" if crop_x is None else fixed_x(crop_x))
            if active and crop_x is None:
                x = f"iw*{(lo + hi) / 2:.4f}-ow/2"
        return _finish_simple(f"fps=30,crop=w={active_w}:h={crop_h_expr}:x={x}:y={crop_y_expr}")
    if framing == "focus":
        x = _focus_x_expr(focus_path, active, shot_cuts=shot_cuts) or (
            f"iw*{(lo + hi) / 2:.4f}-ow/2" if active else "(iw-ow)/2")
        # min() keeps a portrait source from asking for a crop wider than the frame.
        return _finish_simple(f"fps=30,crop=w={active_w}:h={crop_h_expr}:x={x}:y={crop_y_expr}")

    # blur-pad: full frame visible, background = fast 1/4-res blurred copy.
    bw, bh = max(2, (W // 4) // 2 * 2), max(2, (H // 4) // 2 * 2)
    fg_chain = (f"[{vsrc}]setpts=PTS-STARTPTS,fps=30,split=2[bg][fg];"
                f"[bg]scale={W}:{H}:force_original_aspect_ratio=increase,"
                f"crop={W}:{H},scale={bw}:{bh},boxblur=6:2,scale={W}:{H}:flags=bilinear,"
                f"eq=brightness=-0.18:saturation=0.78[bgb];"
                f"[fg]scale={W}:-2:flags=bicubic[fgs];"
                f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2,format=yuv420p{zoom},{fv_in}{fv_out}{grade}{sub}")
    if use_bar:
        return (fg_chain + "[cb_main];"
                f"color=c=#B6FF3C@0.90:s={W}x{bar_h}:d={max(0.5, dur):.2f}:r=30[cb_bar];"
                f"[cb_main][cb_bar]overlay=x='-w+w*min(1\\,t/{max(0.1, dur):.3f})':y=0:shortest=1[v]"), None
    return fg_chain + "[v]", None


def _facecam_graph(sub_name, dur, face_box, W, H, grade_film=False,
                   grain=False, vignette=True):
    """Webcam card on top, native-resolution gameplay below, captions at the bottom.

    The previous layout kept the full 9:16 height by cropping 16:9 to 9:16 and
    scaling 1080 -> 1440. That is a 1.33x upscale of an already compressed live
    stream, which is why the output looked soft. This layout uses a 1080x1080
    gameplay crop (source height is 1080, so no vertical upscale) on a blurred
    background, with a 520x300 face card in the top band and a clean caption band
    underneath. The streamer's face is larger and the game is sharper.
    """
    W, H = int(W), int(H)
    top_h = max(300, min(380, int(H * 0.18)))       # 345 at 1080x1920
    # 1200 is an 11% upscale (not the old 33%); it fills more of the frame while
    # keeping signs and HUD text noticeably sharper than a 9:16 height crop.
    game_h = min(int(W * 1.11), H - top_h - 360)
    game_h = max(720, game_h)
    bottom_h = H - top_h - game_h
    x, y, fw, fh = [float(v) for v in face_box]
    x = max(0.0, min(1.0, x)); y = max(0.0, min(1.0, y))
    fw = max(0.05, min(1.0 - x, fw)); fh = max(0.05, min(1.0 - y, fh))
    card_w = min(560, int(W * 0.52))
    card_h = min(310, top_h - 26)
    card_x = (W - card_w) // 2
    card_y = max(10, (top_h - card_h) // 2)
    fv_in = "fade=t=in:st=0:d=0.18"
    fv_out = f"fade=t=out:st={max(0.0, dur - 0.12):.2f}:d=0.12"
    sub = f",subtitles={sub_name}" if sub_name else ""
    grade = (f",{cinema.cinematic_filters(grain=grain, vignette=vignette)}"
             if grade_film else "")
    game_y = top_h
    chain = (
        f"[0:v]setpts=PTS-STARTPTS,fps=30,split=3[fc_bg][fc_cam][fc_game];"
        # A full-height blurred background keeps the frame designed instead of
        # leaving black bars around the native-resolution game panel.
        f"[fc_bg]scale={max(2, W // 4)}:{max(2, H // 4)}:force_original_aspect_ratio=increase,"
        f"crop={max(2, W // 4)}:{max(2, H // 4)},boxblur=6:2,"
        f"scale={W}:{H}:flags=bilinear,eq=brightness=-0.28:saturation=0.68[fc_bg2];"
        # Face card, slightly larger than the old 520x320 card and never stretched.
        f"[fc_cam]crop=w=iw*{fw:.4f}:h=ih*{fh:.4f}:x=iw*{x:.4f}:y=ih*{y:.4f},"
        f"crop=w=iw:h=ih*0.78:y=ih*0.10,"  # drop the view bar and chat strip
        f"scale={card_w}:{card_h}:force_original_aspect_ratio=increase:flags=bicubic,"
        f"crop={card_w}:{card_h},setsar=1[fc_face];"
        f"[fc_bg2]drawbox=x={card_x}:y={card_y}:w={card_w}:h={card_h}:"
        f"color=black@0.72:t=fill,"
        f"drawbox=x={card_x}:y={card_y}:w={card_w}:h={card_h}:"
        f"color=white@0.22:t=2[fc_topbg];"
        f"[fc_topbg][fc_face]overlay={card_x}:{card_y}[fc_top];"
        # 1080x1080 crop: the source is 1920x1080, so only the sides are removed.
        # Trim the bottom 12% first. Live games burn their own subtitles there;
        # keeping them would print two captions at once.
        f"[fc_game]crop=w=iw:h=ih*0.88:x=0:y=0,"
        f"scale={W}:{W}:force_original_aspect_ratio=increase:flags=bicubic,"
        f"crop={W}:{W}:x=(iw-ow)/2:y=0,setsar=1[fc_game2];"
        f"[fc_top][fc_game2]overlay=0:{game_y}[fc_mid];"
        # A quiet caption band; the ASS text sits above YouTube's bottom UI.
        f"[fc_mid]drawbox=x=0:y={game_y + game_h}:w={W}:h={bottom_h}:"
        f"color=black@0.48:t=fill,"
        f"drawbox=x=0:y={game_y + game_h}:w={W}:h=2:color=white@0.12:t=fill[fc_stack];"
        f"[fc_stack]format=yuv420p,{fv_in},{fv_out}{grade}{sub}[v]"
    )
    return chain


def _audio_fade(dur, lead=0.0, polish=False):
    """Audio fade in/out, or full broadcast -14 LUFS short-form polish chain."""
    if polish:
        return motion.audio_polish_filter(dur, punch=True)
    return (f"afade=t=in:st=0:d=0.15,"
            f"afade=t=out:st={max(0.0, dur - 0.18):.2f}:d=0.18")


def thumbnail(src, at, out, width=540):
    """One frame from the rendered clip, used as the card poster. Cheap and safe:
    a thumbnail failure never fails the clip."""
    try:
        run([ffmpeg(), "-y", "-v", "error", "-ss", f"{max(0.0, float(at)):.3f}",
             "-i", src, "-frames:v", "1", "-vf", f"scale={int(width)}:-2",
             "-q:v", "3", out], timeout=30)
        return out
    except Exception:
        return None


def av_start_times(src):
    """Return (video_start, audio_start) stream PTS, or (0, 0)."""
    try:
        v = a = None
        for st in (probe_info(src).get("streams") or []):
            kind = str(st.get("codec_type") or "").strip()
            raw = st.get("start_time")
            try:
                t = float(raw)
            except (TypeError, ValueError):
                continue
            if kind == "video" and v is None:
                v = t
            elif kind == "audio" and a is None:
                a = t
        if v is not None or a is not None:
            return (0.0 if v is None else v, 0.0 if a is None else a)
    except Exception:
        pass
    try:
        proc = subprocess.run(
            [ffprobe(), "-v", "error", "-show_entries",
             "stream=codec_type,start_time", "-of", "csv=p=0", src],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=20)
        v = a = None
        for line in (proc.stdout or "").splitlines():
            parts = line.split(",")
            if len(parts) < 2:
                continue
            kind, raw = parts[0].strip(), parts[1].strip()
            try:
                t = float(raw)
            except ValueError:
                continue
            if kind == "video" and v is None:
                v = t
            elif kind == "audio" and a is None:
                a = t
        return (0.0 if v is None else v, 0.0 if a is None else a)
    except Exception:
        return (0.0, 0.0)


def av_start_offset(src):
    """Seconds by which audio starts before video (positive) or vice versa.

    HLS section downloads often carry video from the next keyframe (e.g. 6.05s)
    while audio starts at 1.40s. Resetting both streams with setpts/asetpts
    independently then leaves audio 4.65s ahead of the face and captions. This
    offset is used to shift STT words onto the video clock.
    """
    v, a = av_start_times(src)
    return round(v - a, 3)


def _can_stream_copy(src, framing, sub_name, grade, grain, vignette, auto_zoom,
                     ratio, focus_path, active, facecam_box, v_start, a_start,
                     stream_copy=None, motion_preset=None, audio_polish=False,
                     progress_bar=False):
    """True when a plain trim can safely use -c copy without re-encoding."""
    if stream_copy is False:
        return False
    if (sub_name or grade or grain or auto_zoom or facecam_box or focus_path
            or active or (motion_preset and motion_preset != "off")
            or audio_polish or progress_bar):
        return False
    plain_framing = framing in ("copy", "none", "passthrough", None)
    if stream_copy is True:
        return True
    if not plain_framing:
        if vignette or abs(v_start - a_start) > 0.1:
            return False
        sw, sh = _video_size(src)
        tw, th = cinema.ratio_size(ratio)
        if not sw or not sh or sw != tw or sh != th:
            return False
    vcodec = _video_codec(src)
    if vcodec and vcodec not in ("h264", "hevc", "h265"):
        return False
    try:
        for st in (probe_info(src).get("streams") or []):
            if st.get("codec_type") == "audio":
                ac = str(st.get("codec_name") or "").lower()
                if ac and ac not in ("aac", "mp3", "ac3", "eac3"):
                    return False
                break
    except Exception:
        pass
    return True


def _build_encode_cmd(base, vsrc, complex_fg, simple_vf, video_trim_at, af, out, enc):
    enc_name, v_args, pix_fmt = video_encoder_args(enc)
    pix_args = ["-pix_fmt", pix_fmt] if enc_name in ("libx264", "h264_nvenc", "h264_videotoolbox") else []
    if complex_fg is not None:
        fg = complex_fg
        if pix_fmt != "yuv420p" and fg.endswith("[v]"):
            fg = fg[:-3] + f",format={pix_fmt}[v]"
        return base + ["-filter_complex", fg, "-map", "[v]", "-map", "0:a?", *af,
                       *v_args, *pix_args, "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out]
    vtrim = ("trim=start=%.3f," % video_trim_at) if video_trim_at > 0.001 else ""
    vf = vtrim + "setpts=PTS-STARTPTS," + simple_vf
    if pix_fmt != "yuv420p":
        vf += f",format={pix_fmt}"
    return base + ["-vf", vf, "-map", vsrc, "-map", "0:a?", *af,
                   *v_args, *pix_args,
                   "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out]


def cut_clip(src, start, end, out, sub_name=None, cwd=None, framing="focus",
             grade=True, grain=False, ratio="9:16", audio_lead=0.0, crop_x=None,
             vignette=True, auto_zoom=False, focus_path=None, active=None,
             facecam_box=None, stream_copy=None, beat_times=None, shot_cuts=None,
             focus_y=0.40, motion_preset=None, audio_polish=False,
             progress_bar=False):
    """Cut [start,end], reframe vertical (default: focus crop that follows the
    subject), apply beat-aware motion effects/transitions, burn subtitles (.ass)
    if given, and finish edges with audio polish or fades.
    Uses a stream-copy trim path when no transforms/captions are needed, and
    hardware video encoding (NVENC/QSV/VideoToolbox/MF) when available."""
    duration = round(end - start, 2)
    v_start, a_start = av_start_times(src)
    common_start = max(v_start, a_start)
    audio_lead = max(0.0, common_start - a_start)
    video_lead = max(0.0, common_start - v_start)
    audio_trim_at = common_start if audio_lead > 0.001 else 0.0
    video_trim_at = common_start if video_lead > 0.001 else 0.0
    vsrc = f"0:{_video_stream_index(src)}"

    if _can_stream_copy(src, framing, sub_name, grade, grain, vignette, auto_zoom,
                         ratio, focus_path, active, facecam_box, v_start, a_start,
                         stream_copy=stream_copy, motion_preset=motion_preset,
                         audio_polish=audio_polish, progress_bar=progress_bar):
        copy_args = [ffmpeg(), "-y", "-ss", f"{max(0.0, start):.2f}", "-i", src,
                     "-t", f"{duration:.2f}", "-map", vsrc, "-map", "0:a?",
                     "-c", "copy", "-avoid_negative_ts", "make_zero",
                     "-movflags", "+faststart", out]
        try:
            run(copy_args, cwd=cwd, timeout=max(120, int(duration * 4)))
            return out
        except RuntimeError:
            if stream_copy is True and framing in ("copy", "none", "passthrough", None):
                raise

    if facecam_box:
        from . import cinema
        fw, fh = cinema.ratio_size(ratio)
        complex_fg = _facecam_graph(sub_name, duration, facecam_box, fw, fh,
                                    grade_film=grade, grain=grain, vignette=vignette)
        if video_trim_at > 0.001:
            complex_fg = complex_fg.replace("[0:v]setpts=PTS-STARTPTS",
                                            "[0:v]trim=start=%.3f,setpts=PTS-STARTPTS" % video_trim_at, 1)
        simple_vf = None
    else:
        complex_fg, simple_vf = _filtergraph(
            framing, sub_name, duration,
            grade_film=grade, grain=grain, ratio=ratio,
            crop_x=crop_x, vignette=vignette,
            auto_zoom=auto_zoom, focus_path=focus_path,
            vsrc=vsrc, active=active,
            beat_times=beat_times, shot_cuts=shot_cuts,
            focus_y=focus_y, motion_preset=motion_preset,
            progress_bar=progress_bar,
        )
    lead = 0.0
    atrim = ("atrim=start=%.3f," % audio_trim_at) if audio_trim_at > 0.001 else ""
    af = ["-af", atrim + "asetpts=PTS-STARTPTS," + _audio_fade(duration, polish=audio_polish)]
    if lead > 0.01:
        af = ["-af", f"asetpts=PTS-STARTPTS,adelay={int(lead * 1000)}|{int(lead * 1000)}," + _audio_fade(duration + lead, polish=audio_polish)]
    base = [ffmpeg(), "-y", "-ss", f"{max(0.0, start - lead):.2f}", "-i", src,
            "-t", f"{(duration + lead):.2f}"]
    enc = detect_video_encoder()
    timeout = max(900, int((duration + lead) * 12))
    args = _build_encode_cmd(base, vsrc, complex_fg, simple_vf, video_trim_at, af, out, enc)
    try:
        run(args, cwd=cwd, timeout=timeout)
    except RuntimeError:
        if enc != "libx264":
            try:
                args_cpu = _build_encode_cmd(base, vsrc, complex_fg, simple_vf, video_trim_at, af, out, "libx264")
                run(args_cpu, cwd=cwd, timeout=timeout)
                return out
            except RuntimeError:
                pass
        if sub_name:  # libass missing / subtitle parse issue — retry WITHOUT captions
            if facecam_box:
                from . import cinema
                fw, fh = cinema.ratio_size(ratio)
                complex_fg2 = _facecam_graph(None, duration, facecam_box, fw, fh,
                                             grade_film=grade, grain=grain, vignette=vignette)
                simple_vf2 = None
            else:
                complex_fg2, simple_vf2 = _filtergraph(
                    framing, None, duration,
                    grade_film=grade, grain=grain, ratio=ratio,
                    crop_x=crop_x, vignette=vignette,
                    auto_zoom=auto_zoom, focus_path=focus_path,
                    vsrc=vsrc, active=active,
                    beat_times=beat_times, shot_cuts=shot_cuts,
                    focus_y=focus_y, motion_preset=motion_preset,
                    progress_bar=progress_bar,
                )
            args2 = _build_encode_cmd(base, vsrc, complex_fg2, simple_vf2, video_trim_at, af, out, "libx264")
            run(args2, cwd=cwd, timeout=timeout)
            return out + " (captions skipped: libass burn failed)"
        raise
    return out


DEMO_SCRIPT = (
    "Here is the secret nobody tells you about going viral. "
    "The first three seconds decide everything. If your hook is weak, nothing else matters. "
    "Test it yourself. Watch how long people stay when the opening asks a real question. "
    "Now, the second rule. Cut the boring parts. Every pause, every um, every slow intro is a scroll. "
    "The best clips are complete stories. A question, a tension, and a payoff. Nothing else survives. "
    "Third rule. Captions are not optional. Most people watch on mute. "
    "Word by word captions can double your watch time, and watch time is the algorithm's favorite food. "
    "And the last rule. Post consistently, study your own numbers, and let the data pick your next topic. "
    "That is the whole playbook. Simple, but almost nobody does it every single day."
)


def _demo_voice(wav_path):
    """Windows SAPI (COM) TTS → real spoken narration for the demo (offline, no deps)."""
    import base64
    ps = (
        "$voice = New-Object -ComObject SAPI.SpVoice\n"
        "$file = New-Object -ComObject SAPI.SpFileStream\n"
        f"$file.Open('{wav_path}', 3, $false)\n"
        "$voice.AudioOutputStream = $file\n"
        "$voice.Rate = 1\n"
        "$voice.Speak(@'\n" + DEMO_SCRIPT + "\n'@)\n"
        "$file.Close()\n"
    )
    enc = base64.b64encode(ps.encode("utf-16-le")).decode()
    try:
        subprocess.run(["powershell", "-NoProfile", "-EncodedCommand", enc],
                       capture_output=True, timeout=300)
        return os.path.isfile(wav_path) and os.path.getsize(wav_path) > 100000
    except Exception:
        return False


def excitement_peaks(series, mean_db, top_frac=0.30, merge_gap=6.0):
    """Crowd/engine ROAR peaks: where loudness runs hot well above the video's own
    baseline. For a race this is the battle, the overtake, the win — commentary is
    sparse there, but the audio never lies. Returns [(start, end, heat)] regions,
    strongest last."""
    if len(series) < 8:
        return []
    dbs = sorted(db for _, db in series)
    thresh = dbs[max(0, int(len(dbs) * (1.0 - top_frac)))]
    raw, cur = [], None
    for t, db in series:
        if db >= thresh:
            if cur is None:
                cur = [t, t, db - mean_db]
            else:
                cur[1] = t
                cur[2] = max(cur[2], db - mean_db)
        else:
            if cur:
                raw.append(cur)
            cur = None
    if cur:
        raw.append(cur)
    merged = []
    for r in raw:
        if merged and r[0] - merged[-1][1] <= merge_gap:
            merged[-1][1] = r[1]
            merged[-1][2] = max(merged[-1][2], r[2])
        else:
            merged.append(r)
    return [(round(a, 2), round(b, 2), round(h, 2)) for a, b, h in merged if b - a >= 4.0]


def laughter_regions(wav, base_wav=None, mean_db=None):
    """Detect audience/panel laughter acoustically — the strongest viral signal for
    comedy/podcast content. Method: band-pass 300-6000 Hz (speech/laughter band),
    loudness delta vs the rolling baseline, moderate zero-crossing rate. Returns
    [(start, end, peak_db_delta)] merged into regions > 0.8s.
    base_wav: another wav whose overall mean anchors the delta (optional)."""
    proc = subprocess.run(
        [ffmpeg(), "-i", wav, "-af",
         "highpass=f=300,lowpass=f=6000,astats=metadata=1:reset=32,"
         "ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-",
         "-f", "null", "-"],
        capture_output=True, text=True, errors="replace", timeout=900,
    )
    series, t = [], None
    for line in proc.stdout.splitlines():
        m = re.search(r"pts_time:([\d.]+)", line)
        if m:
            t = float(m.group(1))
            continue
        m = re.search(r"RMS_level=(-?[\d.]+|-inf)", line)
        if m and t is not None:
            raw = m.group(1)
            db = -90.0 if raw == "-inf" else float(raw)
            series.append((t, db))
    if len(series) < 8:
        return []
    if mean_db is None:
        ref = base_wav if base_wav else wav
        _, mean_db = loudness_profile(ref)
    # laughter = energy bursts clearly above the video's own baseline
    thresh = mean_db + 7.0
    raw_regions, cur = [], None
    for t, db in series:
        if db > thresh:
            if cur is None:
                cur = [t, t, db - mean_db]
            else:
                cur[1] = t
                cur[2] = max(cur[2], db - mean_db)
        else:
            if cur and cur[1] - cur[0] >= 0.8:
                raw_regions.append(tuple(cur))
            cur = None
    if cur and cur[1] - cur[0] >= 0.8:
        raw_regions.append(tuple(cur))
    # merge regions separated by < 1.5s (laughter comes in waves)
    merged = []
    for r in raw_regions:
        if merged and r[0] - merged[-1][1] < 1.5:
            merged[-1] = (merged[-1][0], r[1], max(merged[-1][2], r[2]))
        else:
            merged.append(r)
    return merged


def laughter_score(wav_regions, a, b):
    """0-1: how much detected laughter falls inside/at a candidate window [a,b]."""
    if not wav_regions:
        return 0.0
    total = 0.0
    for s, e, peak in wav_regions:
        overlap = min(b, e + 1.0) - max(a, s)  # +1s: the reaction trailing the joke counts
        if overlap > 0:
            weight = min(1.0, peak / 12.0)      # louder burst vs baseline → stronger
            total += overlap * weight
    window = max(1.0, b - a)
    return min(1.0, total / (window * 0.35))    # ~35% laugh coverage ≈ saturated


def make_demo_video(out, dur=96):
    """Test source. Real spoken narration when Windows SAPI is available (so Whisper,
    captions and scoring all run on genuine speech); tone cycles as fallback."""
    import tempfile
    voice = os.path.join(tempfile.gettempdir(), "clipblitz_demo_voice.wav")
    if _demo_voice(voice):
        run([ffmpeg(), "-y",
             "-f", "lavfi", "-i", f"testsrc2=size=720x1280:rate=30:duration={dur}",
             "-i", voice, "-shortest", "-c:v", "libx264", "-preset", "ultrafast",
             "-c:a", "aac", out], timeout=300)
        return
    audio = (
        "aevalsrc=if(lt(mod(t\\,8)\\,5)\\,0.4*sin(880*2*PI*t)\\,0):s=44100:d=%d" % dur
    )
    run([ffmpeg(), "-y",
         "-f", "lavfi", "-i", f"testsrc=size=1280x720:rate=30:duration={dur}",
         "-f", "lavfi", "-i", audio,
         "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", out],
        timeout=120)
