"""The v4 pipeline: video in → transcript → audio-energy profile → ProX top-3
→ styled captioned verticals → AI metadata → optional automatic social posting.

Jobs are persisted to data/jobs.json so a refresh (or server restart) never
orphans clips. Every candidate and clip carries its factor breakdown.
"""

import hashlib
import json
import os
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from . import (apex, argon, captions, cinema, ffmpeg_tools, hardware, ingest, learning,
               motion as motion_fx, rights, social, stt, virality)

_SAVE_LOCK = threading.Lock()


def _vision():
    """OpenCV is optional and slow to import at process start. Load it only when a
    face-aware crop or a source-caption check is actually requested."""
    try:
        from . import vision
        return vision
    except Exception:
        return None
from .config import CONFIG

JOBS = {}  # id -> job dict (persisted to jobs.json)
JOBS_FILE = os.path.join(CONFIG["data_dir"], "jobs.json")


def _source_cache_path(src_path, kind):
    try:
        st = os.stat(src_path)
        raw = f"{os.path.abspath(src_path)}|{st.st_size}|{int(st.st_mtime)}|{kind}"
    except OSError:
        return None
    key = hashlib.sha1(raw.encode("utf-8", "replace")).hexdigest()[:20]
    return os.path.join(CONFIG["data_dir"], "cache", f"{key}-{kind}.json")


def _scene_cuts_cached(src_path):
    """Scene detection is the most expensive deterministic measurement on a long
    source. Cache it per unchanged file so a re-run, a re-judge or a verification
    repeat does not pay for the decode twice. An empty result is not cached, so a
    transient failure can be retried."""
    path = _source_cache_path(src_path, "scenes")
    if path:
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                return sorted(float(t) for t in data)
        except (OSError, ValueError, TypeError):
            pass
    marks = ffmpeg_tools.scene_cuts(src_path)
    if path and marks:
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(marks, f)
        except OSError:
            pass
    return marks


def _active_area_cached(src_path):
    """The real picture rectangle inside a pillarboxed/letterboxed source, cached
    per unchanged file. None means the source uses the full frame."""
    path = _source_cache_path(src_path, "active")
    if path:
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and "area" in data:
                val = data["area"]
                return tuple(float(v) for v in val) if isinstance(val, list) and len(val) == 4 else None
            if isinstance(data, list) and len(data) == 4:
                return tuple(float(v) for v in data)
        except (OSError, ValueError, TypeError):
            pass
    area = ffmpeg_tools.detect_active_area(src_path)
    if path:
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"area": list(area) if area else None}, f)
        except OSError:
            pass
    return area


def _caption_band_cached(src_path, vision_mod):
    """Cache burned-in source caption detection per unchanged source file."""
    path = _source_cache_path(src_path, "capband")
    if path:
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and "band" in data:
                val = data["band"]
                return tuple(float(v) for v in val) if isinstance(val, list) and len(val) == 2 else None
        except (OSError, ValueError, TypeError):
            pass
    band = None
    try:
        band = vision_mod.caption_band(src_path, samples=6)
    except Exception:
        band = None
    if path:
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"band": list(band) if band else None}, f)
        except OSError:
            pass
    return band

DEMO_WORDS = ["watch", "clipblitz", "turn", "this", "test", "video", "into", "vertical",
              "clips", "with", "animated", "captions", "in", "every", "style"]

ENGINES = {
    "prox": {"id": "prox", "name": "ProX v5",
             "note": "story-first cuts, judged and quality-gated"},
    "b2":   {"id": "b2", "name": "B2 Pro X",
             "note": "cuts on shot boundaries, film grade, sound leads the cut"},
    "apex": {"id": "apex", "name": "APEX hook-first",
             "note": "retention-first hook cuts: cold-open on the strongest line, tight 8-30s"},
    "argon": {"id": "argon", "name": "ARGON unified",
              "note": "hook + story + cinema in one engine: multi-scale windows, judge, adversarial gate"},
    "both": {"id": "both", "name": "Both engines",
             "note": "one analysis pass, both cuts side by side"},
}

# The rights gate. Consent plus information — never detection evasion. The owner
# answers once per job, before the first upload goes out; the answer is stored on the
# job. Nothing here fingerprints, pitches, speeds, mirrors or otherwise tries to
# trick a platform's content matching, and nothing ever will.
RIGHTS = [
    {"id": "own", "label": "It is my own content",
     "note": "You filmed it, or you own the footage and the audio. Clipping your own "
             "long videos into shorts is the primary use case and is always safe."},
    {"id": "licensed", "label": "I have a licence or written permission",
     "note": "The rights holder gave you permission to cut and publish this material. "
             "Keep the agreement where you can find it."},
    {"id": "fair_use", "label": "It is a transformative fair-use edit",
     "note": "You added genuine commentary, reaction, criticism or teaching and you "
             "publish for that purpose. That is a judgement call, and it is yours."},
]
RIGHTS_IDS = {r["id"] for r in RIGHTS}
RIGHTS_NOTE = ("YouTube's Content ID finds unlicensed re-uploads no matter how they are "
               "edited. This studio confirms your rights; it does not and will not try "
               "to evade content matching.")


def _engine_fields(engine):
    """Render fields implied by an engine choice. ProX v5 is this codebase with the
    cinema layer off: no grade, fixed 9:16, no audio lead - the legacy engine exactly.
    B2 and APEX share the cinema finish; they differ in how the moment is chosen."""
    if engine == "prox":
        return {"cinematic_grade": False, "cinematic_grain": False,
                "ratio": "9:16", "audio_lead": 0.0}
    return {"cinematic_grade": True, "cinematic_grain": False,
            "ratio": "9:16", "audio_lead": 0.0}


def _load_jobs():
    try:
        data = json.load(open(JOBS_FILE, encoding="utf-8"))
        for j in data:
            if j.get("status") in ("queued", "running", "posting") and not j.get("rights_hold"):
                j["status"] = "error"
                j["stage"] = "server restarted — re-run this job"
                j["error"] = "Interrupted by a server restart."
            j.setdefault("engine_id", "b2")
            j.setdefault("engine", ENGINES["b2"]["name"])
            j.setdefault("rights_ok", None)
            j.setdefault("rights_pending", False)
            j.setdefault("licence", None)
            j.setdefault("receipt", None)
            if rights.enabled():
                # a job the strict clearance gate is holding across a restart stays
                # answerable: the rights question (or an override) resumes it, and the
                # override record rides in the certificate
                j.setdefault("rights_override", None)
            j.setdefault("source", {"kind": "upload", "label": j.get("name") or ""})
            JOBS[j["id"]] = j
    except (OSError, ValueError):
        pass


def save():
    with _SAVE_LOCK:
        try:
            os.makedirs(CONFIG["data_dir"], exist_ok=True)
            tmp = JOBS_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(list(JOBS.values())[-40:], f)  # keep the last 40 jobs
            os.replace(tmp, JOBS_FILE)
        except OSError:
            pass


_load_jobs()


def _normalize_loaded_tiers():
    """Old jobs can carry a tier that predates a re-judge. Recompute it from the
    stored score/gate/flags so a 55 never renders as 'strong' after a restart."""
    for j in JOBS.values():
        if j.get("engine_id") != "argon":
            continue
        for c in j.get("clips") or []:
            if not isinstance(c, dict) or "score" not in c:
                continue
            passed = bool((c.get("gate") or {}).get("passed", True))
            c["tier"] = argon._tier(c.get("score", 0), passed,
                                    set(c.get("flags") or []))


_normalize_loaded_tiers()


def new_job(name, style=None, position="bottom", size_scale=1.0, auto_post=False, privacy=None,
            demo=False, framing="focus", top_n=None, engine=None, source=None, auto_zoom=False):
    # One product engine. Legacy engine ids are accepted only so an old caller does
    # not crash; every new job is ARGON.
    engine = "argon"
    job_id = uuid.uuid4().hex[:8]
    JOBS[job_id] = {
        "id": job_id, "name": name, "status": "queued", "stage": "waiting",
        "progress": 0, "clips": [], "candidates": [], "segments": [],
        "error": None, "mode": None, "content_type": None, "picker": None,
        "created": time.time(), "demo": bool(demo), "framing": framing or "focus",
        "style": style or captions.DEFAULT_STYLE,
        "position": position, "size_scale": float(size_scale or 1.0),
        "auto_post": bool(auto_post), "privacy": privacy or CONFIG["privacy"],
        "top_n": int(top_n) if top_n else CONFIG["top_n"],
        "auto_zoom": bool(auto_zoom),
        "engine_id": engine,
        "engine": ENGINES[engine]["name"],
        # rights gate: None until the owner answers once on the Clips screen
        "rights_ok": None, "rights_pending": False,
        # copyright safety: the licence record and the written edit receipt
        "licence": None, "receipt": None,
        "source": dict(source or {"kind": "upload", "label": name}),
    }
    JOBS[job_id].update(_engine_fields("b2" if engine == "both" else engine))
    save()
    return job_id


def set_rights(job, answer):
    """Store the owner's answer to the rights gate on the job (and log no choice:
    answering the gate is not a taste signal about the cut)."""
    if answer not in RIGHTS_IDS:
        return False
    job["rights_ok"] = answer
    job["rights_at"] = time.time()
    save()
    return True


def resume_autopost(job_id):
    """Run the auto-post a job was holding back for the rights gate. Runs in a
    background thread - a real upload blocks for a while."""
    job_ = JOBS.get(job_id)
    if not job_ or not job_.get("rights_pending") or not rights.cleared(job_):
        return False

    def runner():
        targets = (["youtube"] if social.youtube_connected() else []) + ["tiktok"]
        try:
            for i in range(len(job_["clips"])):
                _set(job_, stage=f"auto-posting clip {i + 1}/{len(job_['clips'])} -> {', '.join(targets)}")
                social.post_clip(job_, i, targets, on_update=save, wait=True)
                from . import learning
                learning.log("post", job_["clips"][i], job_)
            _set(job_, rights_pending=False, stage="done", progress=100)
        except Exception as e:
            _set(job_, rights_pending=False, stage=f"auto-post failed: {str(e)[:180]}",
                 status="error")

    threading.Thread(target=runner, daemon=True).start()
    return True


def _variant(job, engine):
    """One product engine. Legacy overrides are accepted but mapped to ARGON."""
    return "argon"


def _set(job, **kw):
    job.update(kw)
    save()


def job(job_id):
    return JOBS.get(job_id)


def _words_for_window(segments, w0, w1):
    """Flatten Whisper word timings inside the window; distribute evenly as fallback."""
    words = []
    for s in segments:
        for w in s.get("words", []):
            if w["end"] > w0 and w["start"] < w1:
                words.append({"word": w["word"], "start": w["start"], "end": w["end"]})
    if words:
        return words
    text_words = []
    for s in segments:
        if s.get("text") and s["end"] > w0 and s["start"] < w1:
            text_words.extend(s["text"].split())
    if not text_words:
        return []
    span = w1 - w0
    step = span / max(len(text_words), 1)
    return [{"word": w, "start": w0 + i * step, "end": w0 + (i + 1) * step}
            for i, w in enumerate(text_words)]


def _waveform(energy, duration, buckets=600):
    """Normalise the ALREADY-MEASURED RMS series into `buckets` values in 0..1 so the
    Transcript timeline can draw the real audio shape. Pure arithmetic on data the
    pipeline already has — no extra ffmpeg pass. Returns [] when the profile is too
    sparse to be honest about, in which case the UI draws nothing."""
    series, mean_db = energy if energy else ([], -30.0)
    if len(series) < 8 or not duration:
        return []
    step = duration / buckets
    sums, counts = [0.0] * buckets, [0] * buckets
    for t, db in series:
        i = min(buckets - 1, max(0, int(t / step)))
        sums[i] += db
        counts[i] += 1
    vals = [sums[i] / counts[i] if counts[i] else mean_db for i in range(buckets)]
    lo, hi = min(vals), max(vals)
    if hi - lo < 6.0:                       # a flat video: show it relative to its own mean
        lo, hi = mean_db - 12.0, mean_db + 3.0
    span = max(1.0, hi - lo)
    return [round(max(0.0, min(1.0, (v - lo) / span)), 3) for v in vals]


def _tighten_edges(job, m):
    """Remove only dead air at the edges of an ARGON cut. The tail is protected when
    measured laughter says the reaction is the payoff; the head is protected by a
    small pre-roll so the first consonant is never clipped."""
    words = _words_for_window(job.get("segments") or [], m["start"], m["end"])
    if not words:
        return m
    try:
        first = min(float(w["start"]) for w in words)
        last = max(float(w["end"]) for w in words)
    except (KeyError, TypeError, ValueError):
        return m
    a, b = float(m["start"]), float(m["end"])
    if first - a > 0.6:
        a = max(0.0, first - 0.15)
    # A fixed tail is the difference between "the sentence ended" and "the clip was
    # chopped". Keep 0.8s of room tone after the last word by default; a measured
    # laugh or crowd reaction gets a little longer. Long dead air is still trimmed.
    tail = float(CONFIG.get("tail_pad", 0.8) or 0.8)
    laugh = float((m.get("measured") or {}).get("tail_laugh", 0.0) or 0.0)
    wanted = max(tail, 1.15) if laugh >= 0.10 else tail
    # The cut point is a real pause, not a fixed offset. Start with the last word
    # that begins before the old end (it may run past it), then walk forward until
    # speech actually pauses. The tail is the room inside that pause. This avoids
    # both failure modes: cutting a word in half, and claiming a tail that is
    # actually filled with the next sentence.
    words = []
    for seg in (job.get("segments") or []):
        for w in seg.get("words", []):
            try:
                words.append((float(w["start"]), float(w["end"])))
            except (KeyError, TypeError, ValueError):
                continue
    words.sort()
    last = 0.0
    for ws, we in words:
        if ws < b:
            last = max(last, we)
    if last:
        limit = b + 5.5
        cut = None
        hit_limit = False
        for ws, we in words:
            if we <= last + 0.01:
                continue
            if ws >= last - 0.01:
                gap = ws - last
                if gap >= 0.50:
                    cand = min(last + wanted, ws - 0.05)
                    if cand - last >= 0.449:
                        cut = cand
                        break
            if we > limit:
                hit_limit = True
                break
            last = max(last, we)
        if cut is None:
            # No usable pause before the next sentence starts. Keep the full tail if
            # the transcript simply ended; otherwise finish the current word and keep
            # the shorter tail rather than chop a syllable.
            cut = last + (min(wanted, 0.30) if hit_limit else wanted)
            if hit_limit and ws > last:
                # Never let the short fallback tail land inside the word that
                # triggered the limit. End before that word instead.
                cut = max(last, min(cut, ws - 0.05))
        b = cut
    src_end = job.get("duration")
    if src_end:
        b = min(b, float(src_end))
    if b - a >= 5.0 and (abs(a - m["start"]) > 0.01 or abs(b - m["end"]) > 0.01):
        out = dict(m)
        out["start"], out["end"] = round(a, 2), round(b, 2)
        out["tail"] = round(max(0.0, b - last), 2)
        out["_tightened"] = True
        return out
    return m


def _render_clip(job, src_path, m, base, clips_dir, engine=None):
    """Cut + caption one moment. Returns the clip dict (appended by caller).

    engine=None means the job's own engine; "prox"/"b2" render that specific variant
    (used by the both-engines job and by re-renders from the comparison view)."""
    eng = engine or job.get("engine_id", "argon")
    if eng == "both":
        eng = "b2"
    if eng == "argon":
        m = _tighten_edges(job, m)
    fields = _engine_fields(eng)
    position = job.get("position", "bottom")
    band = job.get("source_caption_band")
    moved_captions = False
    if band and position == "bottom":
        # The source already has burned-in captions near the bottom. Put the new
        # captions above them instead of double-printing two different readings.
        position = "top"
        moved_captions = True
    words = _words_for_window(job["segments"], m["start"], m["end"])
    if not words and job.get("demo"):
        span = max(1.0, m["end"] - m["start"])
        step = span / len(DEMO_WORDS)
        words = [{"word": w, "start": m["start"] + i * step, "end": m["start"] + (i + 1) * step}
                 for i, w in enumerate(DEMO_WORDS)]
    # Clip-relative beats and internal shot cuts drive both kinetic captions and
    # beat-aware punch-in motion effects without extra ffmpeg passes when cached.
    m0, m1 = float(m["start"]), float(m["end"])
    scene_list = job.get("scene_times") or []
    shot_cuts = [round(float(t) - m0, 3) for t in scene_list
                 if m0 + 0.4 < float(t) < m1 - 0.4]
    energy_pts = job.get("energy_series") or []
    beat_times = (motion_fx.beat_marks_from_energy(energy_pts, start=m0, end=m1)
                  if energy_pts else [])
    ass_name = None
    if words:
        ass_path = os.path.join(clips_dir, base + ".ass")
        captions.build_ass(words, (m["start"], m["end"]),
                           job["style"], job["size_scale"], position, ass_path,
                           beat_times=beat_times)
        ass_name = base + ".ass"  # relative → ffmpeg runs with cwd=clips_dir (path-safe)
    # The transformative-edit layers this render actually applied. Every entry is a real
    # step taken by this render - captions burned into the pixels, a vertical reframe,
    # the film grade - so the badge on the card is a fact, not a claim about
    # the law. (Whether a use is fair is the owner's call, made on the rights gate.)
    layers = []
    if ass_name:
        layers.append("kinetic active-word captions")
    framing = job.get("framing", "focus")
    active = job.get("active_area")
    layers.append("vertical reframing")
    if framing == "blur":
        layers.append("blur pad")
    elif framing == "focus":
        layers.append("subject-following focus crop")
    else:
        layers.append("fixed crop")
    if fields["cinematic_grade"]:
        layers.append("crisp mobile grade + sharpen" if eng == "argon"
                      else "film grade (S-curve + vignette)")
    if m.get("_tightened"):
        layers.append("edge silence trimmed")
    if moved_captions:
        layers.append("captions moved above the source's burned-in text")
    motion_preset = ("off" if eng == "prox"
                     else (job.get("motion_preset")
                           or ("punchy" if job.get("auto_zoom") else "dynamic")))
    if motion_preset != "off":
        layers.append("beat-aware punch-in motion + transition accents")
    use_audio_polish = (eng != "prox")
    if use_audio_polish:
        layers.append("-14 LUFS loudness & speech polish")

    crop_x = None
    focus_path = None
    focus_y = 0.40
    if framing in ("focus", "auto"):
        try:
            v = _vision()
            if v and v.available():
                if hasattr(v, "focus_xy_path"):
                    fxy = v.focus_xy_path(src_path, m["start"], m["end"])
                    if fxy:
                        focus_path = [(t, x) for t, x, _y in fxy]
                        ys = sorted(y for _t, _x, y in fxy)
                        focus_y = ys[len(ys) // 2]
                else:
                    focus_path = v.focus_path(src_path, m["start"], m["end"], samples=10)
                if not focus_path and framing == "auto":
                    crop_x = v.face_crop_x(src_path, m["start"], m["end"])
        except Exception:
            focus_path = None
            crop_x = None
        layers.append("subject-following focus crop" if focus_path
                      else "centre focus crop")

    note = ffmpeg_tools.cut_clip(src_path, m["start"], m["end"],
                                 os.path.join(clips_dir, base + ".mp4"), ass_name,
                                 cwd=clips_dir, framing=framing,
                                 grade=fields["cinematic_grade"],
                                 grain=fields["cinematic_grain"],
                                 ratio="9:16" if eng == "prox" else (job.get("ratio") or "9:16"),
                                 audio_lead=fields["audio_lead"], crop_x=crop_x,
                                 vignette=(eng != "argon"), auto_zoom=job.get("auto_zoom", False),
                                 focus_path=focus_path, active=active,
                                 beat_times=beat_times, shot_cuts=shot_cuts,
                                 focus_y=focus_y, motion_preset=motion_preset,
                                 audio_polish=use_audio_polish,
                                 progress_bar=(eng == "argon"))
    thumb = None
    try:
        thumb_path = os.path.join(clips_dir, base + ".jpg")
        if ffmpeg_tools.thumbnail(os.path.join(clips_dir, base + ".mp4"),
                                  min(1.0, max(0.2, (m["end"] - m["start"]) * 0.15)),
                                  thumb_path):
            thumb = f"/clips/{base}.jpg"
    except Exception:
        thumb = None
    return {
        "file": f"/clips/{base}.mp4",
        "thumb": thumb,
        "ass": f"/clips/{base}.ass" if ass_name else None,
        "note": note if isinstance(note, str) and "skipped" in note else None,
        "title": m.get("title", "Clip"),
        "hook": m.get("hook", ""),
        "reason": m.get("reason", ""),
        "verdict": m.get("verdict", ""),
        "qc": m.get("qc", ""),
        "cinema": m.get("cinema", "") if eng == "b2" else "",
        "ratio": "9:16" if eng == "prox" else (job.get("ratio") or "9:16"),
        "engine": ENGINES[eng]["name"],
        "engine_id": eng,
        "topic": m.get("topic", ""),
        "score": m.get("score"),
        "score_trace": m.get("score_trace") or {},
        "raw_features": m.get("raw_features") or {},
        "hook_speed": m.get("hook_speed", 0.0),
        "factors": m.get("factors", {}),
        "measured": m.get("measured", {}),
        "tier": m.get("tier"),
        "gate": m.get("gate"),
        "flags": m.get("flags") or [],
        "argon": m.get("argon"),
        "emotion_label": m.get("emotion_label"),
        "emotion_scores": m.get("emotion_scores") or {},
        "emotion": m.get("emotion") or {},
        "text_stats": m.get("text_stats") or {},
        "comedy_context": bool(m.get("comedy_context")),
        "start": round(m["start"], 1), "end": round(m["end"], 1),
        "duration": round(m["end"] - m["start"], 1),
        "tail": m.get("tail"),
        "style": job["style"],
        "position": position,
        "rank": m.get("rank"),
        "custom": bool(m.get("custom")),
        "transformative": layers,
        "laugh_ending": bool(m.get("laugh_ending")),
        "meta": m.get("meta", {}),
        "post": {},
    }


def process(job_id, src_path):
    job_ = JOBS[job_id]
    eng = job_.get("engine_id", "argon")
    clips_dir = os.path.join(CONFIG["data_dir"], "clips")
    tmp_dir = os.path.join(CONFIG["data_dir"], "tmp")
    os.makedirs(clips_dir, exist_ok=True)
    os.makedirs(tmp_dir, exist_ok=True)

    try:
        hw = hardware.profile(refresh=True)
        if not hw.get("render_capable"):
            raise RuntimeError(hw.get("reason") or "This device can't render clips.")
        _set(job_, status="running", stage="probing video", progress=4)
        duration = ffmpeg_tools.duration_of(src_path)  # fails with a clear message if unreadable
        _set(job_, duration=duration)

        wav = os.path.join(tmp_dir, f"{job_id}.wav")
        v = _vision()
        _set(job_, stage="analysing audio, visuals & transcript", progress=10)

        def _audio_branch():
            ffmpeg_tools.extract_audio(src_path, wav)
            en = ffmpeg_tools.loudness_profile(wav)
            with ThreadPoolExecutor(max_workers=2) as aex:
                f_laugh = aex.submit(ffmpeg_tools.laughter_regions, wav, None, en[1])
                segs = ingest.captions_for(src_path)
                if segs:
                    tx_mode = "captions"
                else:
                    tx_mode = stt_mode()
                    segs = stt.transcribe_cached(wav, tx_mode, source=src_path)
                lgs = f_laugh.result()
            return en, lgs, segs, tx_mode

        def _cinema_branch():
            scene_cache = os.path.join(CONFIG["data_dir"], "cache", f"{job_id}-scenes.json")
            marks = cinema.load_scene_cache(scene_cache)
            if not marks:
                marks = cinema.scene_map(src_path)
                cinema.save_scene_cache(scene_cache, marks)
            mot = cinema.motion_map(src_path, 0.0, duration)
            return marks, mot

        with ThreadPoolExecutor(max_workers=4) as ex:
            f_audio = ex.submit(_audio_branch)
            f_active = ex.submit(_active_area_cached, src_path)
            f_scenes = ex.submit(_scene_cuts_cached, src_path)
            f_capband = (ex.submit(_caption_band_cached, src_path, v)
                         if (eng == "argon" and v and v.available()) else None)
            f_cinema = ex.submit(_cinema_branch) if eng in ("b2", "both") else None

            energy, laughs, segments, mode = f_audio.result()
            active_area = f_active.result()
            scenes = f_scenes.result()
            source_caption_band = f_capband.result() if f_capband else None
            if f_cinema:
                cinema_marks, motion = f_cinema.result()
            elif eng == "argon":
                cinema_marks = [(round(float(t), 2), 1.0) for t in scenes]
                motion = None
            else:
                cinema_marks, motion = None, None

        _set(job_,
             active_area=list(active_area) if active_area else None,
             laughs=len(laughs),
             scenes=len(scenes),
             scene_times=[round(float(t), 2) for t in scenes[:400]],
             source_caption_band=source_caption_band,
             shots=len(cinema_marks) if cinema_marks else 0,
             motion_points=len(motion) if motion else 0,
             segments=segments,
             stage=f"{'using source captions' if mode == 'captions' else f'transcribed via {mode}'} ({len(segments)} blocks)",
             progress=40)
        # Keep the raw RMS curve in memory only during rendering (not bloated in jobs.json)
        job_["energy_series"] = energy[0] if energy else []

        _set(job_, stage=f"{ENGINES[eng]['name']}: mining + measuring candidates", progress=52)
        # engine selects which selection pass runs. "both" passes None to the story engine
        # on purpose: one analysis pass has exactly one ranking, and the two cuts are two
        # renders of it. APEX is its own selection pass (hook-first, not story-first).
        if eng == "argon":
            moments, candidates, picker, content_type = argon.rank(
                segments, duration, count=job_.get("top_n") or CONFIG["top_n"],
                energy=energy, laughs=laughs, scenes=scenes,
                cinema_marks=cinema_marks, motion=motion)
        elif eng == "apex":
            moments, candidates, picker, content_type = apex.rank(
                segments, duration, count=job_.get("top_n") or CONFIG["top_n"],
                energy=energy, laughs=laughs, scenes=scenes,
                cinema_marks=cinema_marks, motion=motion)
        else:
            moments, candidates, picker, content_type = virality.rank(
                segments, duration, count=job_.get("top_n") or CONFIG["top_n"],
                energy=energy, laughs=laughs, scenes=scenes,
                cinema_marks=cinema_marks, motion=motion,
                engine=eng if eng in ("prox", "b2") else None)
        _set(job_, mode=f"{mode}+{picker}", content_type=content_type, picker=picker,
             engine=ENGINES[eng]["name"], engine_id=eng,
             shots=len(cinema_marks) if cinema_marks else 0,
             candidates=[{k: c[k] for k in c if k != "meta"} for c in candidates],
             # real measured audio + the mined peak regions, for the Transcript timeline
             waveform=_waveform(energy, duration),
             moments=[{k: m[k] for k in ("start", "end", "heat", "roar", "cuts") if k in m}
                      for m in moments])
        if not moments:
            raise RuntimeError("No clip candidates could be produced from this video.")

        _set(job_, stage="writing titles, descriptions & hashtags", progress=60)
        meta = virality.generate_metadata(moments, segments)
        for i, m in enumerate(moments):
            m["meta"] = meta.get(i, {})

        # both: two variants per moment from ONE analysis pass - the ProX cut is the same
        # edit without the cinema layer (raw_start/raw_end = the pre-cinema window carrying
        # the full non-cinema polish), the B2 cut uses the cinema-snapped bounds; titles,
        # judge verdicts and scores are shared (the judge ran once, on the shared analysis).
        # APEX moments carry no raw_start/raw_end - the engine renders its own window.
        variants = []                      # (moment_index, moment, engine_id, start, end)
        for mi, m in enumerate(moments, start=1):
            if eng in ("prox", "both"):
                variants.append((mi, m, "prox",
                                 m.get("raw_start", m["start"]), m.get("raw_end", m["end"])))
            if eng in ("b2", "both"):
                variants.append((mi, m, "b2", m["start"], m["end"]))
            if eng == "apex":
                variants.append((mi, m, "apex", m["start"], m["end"]))
            if eng == "argon":
                variants.append((mi, m, "argon", m["start"], m["end"]))

        total = max(len(variants), 1)
        try:
            workers = int(os.environ.get("CB_RENDER_WORKERS", "3") or 3)
        except ValueError:
            workers = 3
        workers = max(1, min(workers, total))
        if workers == 1:
            for i, (mi, m, veng, v0, v1) in enumerate(variants):
                _set(job_, stage=f"rendering clip {i + 1}/{total} ({ENGINES[veng]['name']})",
                     progress=64 + int(30 * i / total))
                base = f"{job_id}_{i + 1}"
                clip = _render_clip(job_, src_path, dict(m, start=v0, end=v1), base, clips_dir,
                                    engine=veng)
                clip["rank"] = i + 1
                clip["moment"] = mi
                job_["clips"].append(clip)
                save()
        else:
            _set(job_, stage=f"rendering {total} clips in parallel ({workers} workers)", progress=66)
            def _do_render(idx_item):
                i, (mi, m, veng, v0, v1) = idx_item
                base = f"{job_id}_{i + 1}"
                clip = _render_clip(job_, src_path, dict(m, start=v0, end=v1), base, clips_dir,
                                    engine=veng)
                clip["rank"] = i + 1
                clip["moment"] = mi
                return i, clip
            with ThreadPoolExecutor(max_workers=workers) as rex:
                rendered = list(rex.map(_do_render, enumerate(variants)))
            rendered.sort(key=lambda pair: pair[0])
            job_["clips"].extend(clip for _, clip in rendered)
            _set(job_, progress=94)

        _set(job_, status="done", stage=f"top {len(job_['clips'])} clips ready", progress=96)

        if job_["auto_post"] and job_["clips"]:
            if not rights.cleared(job_):
                # The rights gate. Consent + information, never a bypass: we stop before
                # the first automatic upload and put the question on the Clips screen.
                # Answering it resumes this exact post from resume_autopost().
                _set(job_, rights_pending=True,
                     stage="auto-post paused — confirm your rights on the Clips screen")
            else:
                platforms = ["youtube"] if social.youtube_connected() else []
                assisted = ["tiktok"]  # assisted package is always prepared for TikTok
                targets = platforms + assisted
                for i in range(len(job_["clips"])):
                    _set(job_, status="running", progress=97,
                         stage=f"auto-posting clip {i + 1}/{len(job_['clips'])} → {', '.join(targets)}")
                    social.post_clip(job_, i, targets, on_update=save, wait=True)
                    learning.log("post", job_["clips"][i], job_)

        # QC re-check: if the judge was rate-limited during the run, cool down and retry
        # — verdicts/scores refresh without re-rendering (windows never change here).
        if argon.has_brain() and any(c.get("qc") != "verified" for c in job_["clips"]):
            _set(job_, status="running", progress=98, stage="QC judge re-check (rate-limit cooldown)")
            time.sleep(20)
            try:
                if eng == "argon":
                    ok = argon.rejudge_clips(job_["clips"], segments,
                                             job_.get("content_type") or "other")
                else:
                    ok = virality.rejudge(job_["clips"], segments,
                                          job_.get("content_type") or "other")
                # A downgraded cut must not keep a stale "strong" badge. Drop rejected
                # clips even if that leaves an empty podium: a job with no strong clip
                # is more honest than three clips the final judge just rejected.
                kept = [c for c in job_["clips"] if c.get("tier") != "reject"]
                if kept:
                    job_["clips"] = kept
                elif job_["clips"]:
                    job_["clips"] = []
                    job_["empty_reason"] = ("The final judge rejected every rendered cut. "
                                            "Try a source with self-contained stories, or "
                                            "use a manual cut from the transcript.")
                    _set(job_, stage="no clip passed the final judge")
                save()
                if ok:
                    _set(job_, stage=f"QC judge verified {ok}/{len(job_['clips'])} clips")
            except Exception:
                pass

        # copyright safety: write the edit receipt now that the clips exist. No source
        # hash here - a receipt is written on every job, and hashing a long video would
        # cost real time; the on-demand receipt (API/CLI) hashes both source and renders.
        try:
            path = rights.write_receipt(job_, hash_source=False)
            if path:
                _set(job_, receipt=path)
        except Exception:
            pass
        _set(job_, status="done", progress=100,
             stage=(job_.get("empty_reason") and "no clip passed the final judge") or "done")
    except Exception as e:
        import traceback
        tb = traceback.format_exc().strip().splitlines()
        msg = str(e or "").strip()
        if msg.startswith("ffmpeg"):
            detail = msg
        else:
            detail = f"{msg} || {' <- '.join(tb[-4:-1])}"
        if len(detail) > 900:
            detail = detail[:520] + " ... " + detail[-320:]
        _set(job_, status="error", error=detail[:900], stage="failed")
    finally:
        job_.pop("energy_series", None)
        junk = os.path.join(CONFIG["data_dir"], "tmp", f"{job_id}.wav")
        if os.path.exists(junk):
            os.remove(junk)


def render_candidate(job_id, cand_index, style=None, position=None, size_scale=None, engine=None):
    """Render (or re-render) one candidate — a runner-up or a restyle of an existing cut."""
    job_ = JOBS.get(job_id)
    if not job_:
        return None, "unknown job"
    held, why = rights.render_hold(job_)
    if held:
        return None, why
    cands = job_.get("candidates") or []
    if not isinstance(cand_index, int) or not 0 <= cand_index < len(cands):
        return None, "unknown candidate"
    src = job_.get("src") or _find_source(job_id)
    if not src or not os.path.isfile(src):
        return None, "source video no longer on disk — re-upload to re-render"
    if style:
        job_["style"] = style
    if position:
        job_["position"] = position
    if size_scale:
        job_["size_scale"] = float(size_scale)
    cand = dict(cands[cand_index])
    cand["custom"] = cand.get("custom", False)
    cand["rank"] = len(job_["clips"]) + 1
    clips_dir = os.path.join(CONFIG["data_dir"], "clips")
    base = f"{job_id}_{len(job_['clips']) + 1}_{int(time.time()) % 10000}"
    try:
        clip = _render_clip(job_, src, cand, base, clips_dir, engine=_variant(job_, engine))
    except Exception as e:
        return None, str(e)[:300]
    clip["rank"] = len(job_["clips"]) + 1
    job_["clips"].append(clip)
    _set(job_, status="done", error=None, stage="candidate rendered", progress=100)
    save()
    learning.log("render", clip, job_)
    return clip, None


def render_custom(job_id, start, end, style=None, engine=None):
    """Cut a user-dragged window; it goes through the same honest measurement."""
    job_ = JOBS.get(job_id)
    if not job_:
        return None, "unknown job"
    held, why = rights.render_hold(job_)
    if held:
        return None, why
    try:
        start, end = float(start), float(end)
    except (TypeError, ValueError):
        return None, "bad start/end"
    duration = job_.get("duration") or 0
    if duration and end > duration:
        end = duration
    if not (0 <= start < end) or end - start < 3:
        return None, "window must be at least 3 seconds"
    cap = (argon.MAX_S if job_.get("engine_id") == "argon"
           else apex.MAX_S if job_.get("engine_id") == "apex" else 120)
    if end - start > cap:
        end = start + cap
    if style:
        job_["style"] = style
    if job_.get("engine_id") == "argon":
        m = argon.rank_single(job_.get("segments") or [], duration or end + 1, None,
                              start, end)
    elif job_.get("engine_id") == "apex":
        m = apex.rank_single(job_.get("segments") or [], duration or end + 1, None,
                             start, end)
    else:
        m = virality.rank_single(job_.get("segments") or [], duration or end + 1,
                                 None, start, end)
    m["custom"] = True
    m["title"] = f"Custom cut {m['start']:.0f}-{m['end']:.0f}s"
    m["meta"] = virality.fallback_metadata([m])[0]
    m["rank"] = len(job_["clips"]) + 1
    src = job_.get("src") or _find_source(job_id)
    if not src or not os.path.isfile(src):
        return None, "source video no longer on disk — re-upload to re-render"
    clips_dir = os.path.join(CONFIG["data_dir"], "clips")
    base = f"{job_id}_custom_{int(time.time()) % 100000}"
    try:
        clip = _render_clip(job_, src, m, base, clips_dir, engine=_variant(job_, engine))
    except Exception as e:
        return None, str(e)[:300]
    clip["rank"] = len(job_["clips"]) + 1
    job_["clips"].append(clip)
    _set(job_, status="done", error=None, stage="custom cut ready", progress=100)
    save()
    learning.log("custom", clip, job_)
    return clip, None


def _find_source(job_id):
    """Locate the most likely source file for a persisted job after a restart."""
    up_dir = os.path.join(CONFIG["data_dir"], "uploads")
    if not os.path.isdir(up_dir):
        return None
    candidates = [os.path.join(up_dir, f) for f in os.listdir(up_dir)]
    video = [p for p in candidates if p.lower().endswith((".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi"))]
    return max(video, key=os.path.getmtime) if video else None


def start(job_id, src_path):
    job_ = JOBS[job_id]
    job_["src"] = src_path
    job_["src_name"] = os.path.basename(src_path)
    job_.pop("rights_hold", None)
    rights.remember_source(job_, path=src_path)      # the registry: where this came from
    held, why = rights.render_hold(job_)
    if held:
        # the strict clearance gate: imported media does not even render until the
        # owner has answered the rights question or recorded an override. Resume
        # happens from resume_render() the moment it is cleared by hand.
        job_.update(status="queued", stage=why, progress=0, rights_hold=True)
        save()
        return job_id
    save()
    threading.Thread(target=process, args=(job_id, src_path), daemon=True).start()
    return job_id


def start_from_url(job_id, url):
    """Download a video from a URL (YouTube via yt-dlp, or a direct media link),
    then run the normal pipeline on it."""
    from . import ingest

    job_ = JOBS[job_id]
    job_.pop("rights_hold", None)
    rights.remember_source(job_, url=url)
    held, why = rights.render_hold(job_)
    if held:
        job_.update(status="queued", stage=why, progress=0, rights_hold=True)
        save()
        return job_id

    def runner():
        job_ = JOBS[job_id]
        try:
            _set(job_, status="running", stage="downloading video from URL", progress=1)
            src = ingest.download(url, os.path.join(CONFIG["data_dir"], "uploads"))
            JOBS[job_id]["src"] = src
            JOBS[job_id]["src_name"] = os.path.basename(src)
            # source awareness: keep the uploader/video id yt-dlp already reported, so
            # the clip card can name the real source and flag a channel that is not the
            # one connected for posting (a reminder to check your rights, not a verdict)
            info = ingest.info_for(src)
            JOBS[job_id]["source"] = {
                "kind": "youtube" if info.get("id") else "url",
                "url": url,
                "video_id": info.get("id") or "",
                "uploader": info.get("uploader") or info.get("channel") or "",
                "channel": info.get("channel") or "",
                "title": info.get("title") or "",
            }
            rights.remember_source(JOBS[job_id], path=src, url=url)
            base = os.path.splitext(os.path.basename(src))[0]
            pretty = re.sub(r"^yt_[A-Za-z0-9_-]+_\d+_", "", base)  # strip yt_<id>_<ts>_ prefix
            if len(pretty) > 3 and re.fullmatch(r"[A-Za-z0-9_-]{11}", JOBS[job_id].get("name") or ""):
                JOBS[job_id]["name"] = pretty  # URL-slug name -> real video title
            save()
            process(job_id, src)
        except Exception as e:
            _set(job_, status="error", error=str(e)[:400], stage="download failed")

    threading.Thread(target=runner, daemon=True).start()
    return job_id


def resume_render(job_id):
    """Start a render the strict clearance gate was holding, now cleared by hand.
    Returns True when the render was (re)started."""
    job_ = JOBS.get(job_id)
    if not job_ or not job_.get("rights_hold"):
        return False
    src = job_.get("src")
    if src and os.path.isfile(src):
        job_["rights_hold"] = False
        save()
        start(job_id, src)
        return True
    url = (job_.get("source") or {}).get("url")
    if url:
        job_["rights_hold"] = False
        save()
        start_from_url(job_id, url)
        return True
    _set(job_, rights_hold=False, status="error", stage="failed",
         error="the held source is no longer on disk - re-import it")
    return False


def stt_mode():
    from .config import stt_mode as resolve
    return resolve()
