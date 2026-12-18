"""Speech-to-text: OpenAI-compatible API, local faster-whisper, or offline heuristic.

v4: long videos are automatically split into <24 MB WAV parts (on silence boundaries),
transcribed piece by piece and stitched back with time offsets — so the API's 25 MB
upload cap can't kill a 1-hour podcast anymore. Transient provider errors (429/5xx)
are retried with backoff. Every segment may carry word-level timings
[{word, start, end}] which the caption engine uses for word-by-word animation.
"""

import hashlib
import json
import os
import re
import threading
import time
import uuid
import urllib.error
import urllib.request

from . import ffmpeg_tools
from .config import CONFIG, ffmpeg

# 16 kHz mono 16-bit WAV = 32 000 bytes/sec; providers cap uploads at 25 MB.
MAX_PART_SECS = 700  # ~22.4 MB per part, safely under the cap
_FALLBACK_STT_MODEL = "whisper-large-v3"  # if the configured name 404s (provider churn)


def _multipart(wav, model, word_granularity):
    boundary = uuid.uuid4().hex
    with open(wav, "rb") as f:
        audio = f.read()
    parts = [
        ("model", model),
        ("response_format", "verbose_json"),
    ]
    if word_granularity:
        parts.append(("timestamp_granularities[]", "word"))
    body = b""
    for k, v in parts:
        body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
    body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
             f"filename=\"audio.wav\"\r\nContent-Type: audio/wav\r\n\r\n").encode() + audio + \
            f"\r\n--{boundary}--\r\n".encode()
    return body, boundary


def _target():
    """Where transcription goes: the provider marked 'Use for speech-to-text' in the
    generic Connect store, or the legacy .env endpoint when no store exists yet.
    Returns {base, key, model, headers}."""
    try:
        from . import providers
        p = providers.stt_provider()
    except Exception:
        p = None
    if p:
        return {"base": p["base"].rstrip("/"), "key": p.get("key") or "",
                "model": p.get("stt_model") or "whisper-1",
                "headers": p.get("headers") or {}}
    return {"base": CONFIG["ai_base"].rstrip("/"), "key": CONFIG["ai_key"],
            "model": CONFIG["stt_model"], "headers": {}}


def _post(url, body, boundary, key="", headers=None):
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "User-Agent": "ClipBlitz/0.2",
        **({"Authorization": f"Bearer {key}"} if key else {}),
        **(headers or {}),
    })
    last = None
    for attempt in range(3):  # 429/5xx/network → backoff retries, then give up cleanly
        try:
            with urllib.request.urlopen(req, timeout=900) as res:
                return json.loads(res.read())
        except urllib.error.HTTPError as e:
            if e.code in (400, 413, 422):
                raise  # provider won't take this request as-is — let caller adapt
            last = e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last = e
        time.sleep(3 + attempt * 5)
    raise RuntimeError(f"transcription service unreachable after retries: {last}")


def _attach_words(segments, words):
    """Slice the global word list into its segments — a word belongs to the segment
    whose span covers its midpoint (boundary words are never dropped)."""
    if not words:
        return segments
    for seg in segments:
        seg["words"] = []
    for w in words:
        token = w["word"].strip()
        if not token:
            continue
        mid = (w["start"] + w["end"]) / 2
        for seg in segments:
            if seg["start"] - 0.05 <= mid <= seg["end"] + 0.05:
                seg["words"].append({"word": token, "start": w["start"], "end": w["end"]})
                break
    return segments


def _segments_from_words(words, max_gap=1.2, max_len=9.0):
    """When the provider returns word timings but no segments (Groq whisper-large-v3-turbo
    with word granularity does exactly this), group the word stream into sentence-ish
    blocks: split on sentence punctuation, big pauses, or a max block length."""
    segs, cur, cur_start = [], [], None
    for w in words:
        token = (w.get("word") or "").strip()
        if not token:
            continue
        if cur and (w["start"] - cur[-1]["end"] > max_gap
                    or cur[-1]["start"] - cur_start > max_len
                    or re.search(r"[.!?…]$", cur[-1]["word"])):
            segs.append({"start": cur_start, "end": cur[-1]["end"],
                         "text": " ".join(x["word"].strip() for x in cur), "words": list(cur)})
            cur, cur_start = [], None
        if not cur:
            cur_start = w["start"]
        cur.append(w)
    if cur:
        segs.append({"start": cur_start, "end": cur[-1]["end"],
                     "text": " ".join(x["word"].strip() for x in cur), "words": list(cur)})
    return segs


def _api_one(wav):
    """One provider call for one (already size-safe) wav file."""
    target = _target()
    url = f"{target['base']}/audio/transcriptions"

    def call(word_granularity, model=None):
        body, boundary = _multipart(wav, model or target["model"], word_granularity)
        return _post(url, body, boundary, target["key"], target["headers"])

    try:
        data = call(True)          # word timings if the provider supports them
    except urllib.error.HTTPError as e:
        if e.code == 404:          # model name the provider retired — try the known one
            try:
                data = call(True, model=_FALLBACK_STT_MODEL)
                return _api_segments(data, wav)
            except urllib.error.HTTPError:
                pass               # fall through to the plain-granularity retries below
        if e.code not in (400, 422):
            raise
        data = call(False)         # provider rejected word granularity — retry plain

    words = [w for w in (data.get("words") or []) if (w.get("word") or "").strip()
             and w.get("end", 0) > w.get("start", 0)]
    segments = data.get("segments") or []
    if segments:
        out = [{"start": s["start"], "end": s["end"], "text": s["text"].strip()}
               for s in segments if s.get("text", "").strip()]
        return _attach_words(out, words)
    if words:
        return _segments_from_words(words)   # Groq word-mode: words but no segments
    if data.get("text"):
        return [{"start": 0.0, "end": ffmpeg_tools.duration_of(wav),
                 "text": data["text"], "words": []}]
    return []


def _api_segments(data, wav):
    """Shared shape-tolerant conversion of a provider transcription response."""
    words = [w for w in (data.get("words") or []) if (w.get("word") or "").strip()
             and w.get("end", 0) > w.get("start", 0)]
    segments = data.get("segments") or []
    if segments:
        out = [{"start": s["start"], "end": s["end"], "text": s["text"].strip()}
               for s in segments if s.get("text", "").strip()]
        return _attach_words(out, words)
    if words:
        return _segments_from_words(words)
    if data.get("text"):
        return [{"start": 0.0, "end": ffmpeg_tools.duration_of(wav),
                 "text": data["text"], "words": []}]
    return []


def _plan_chunks(wav, total):
    """Split a long wav into <MAX_PART_SECS parts, cutting at silence midpoints.
    Silence midpoints that sit at the very end of the file are ffmpeg's EOF marker,
    not real pauses (race/engine audio never drops below -30dB) — they must never
    be chosen as a cut, or the whole file goes out as one oversized request (413)."""
    proc = ffmpeg_tools.run([ffmpeg(), "-i", wav, "-af", "silencedetect=noise=-30dB:d=0.5",
                             "-f", "null", "-"], timeout=600)
    starts = [float(m) for m in re.findall(r"silence_start: ([\d.]+)", proc.stderr)]
    ends = [float(m) for m in re.findall(r"silence_end: ([\d.]+)", proc.stderr)]
    silences = [(s, e) for s, e in zip(starts, ends) if s < total * 0.98 and e <= total * 0.995]

    chunks, cursor = [], 0.0
    while total - cursor > MAX_PART_SECS:
        target = cursor + MAX_PART_SECS * 0.85
        cut = None
        for s, e in silences:  # nearest silence midpoint around the target
            mid = (s + e) / 2
            if cursor + 60 < mid < total - 30 and (cut is None or abs(mid - target) < abs(cut - target)):
                cut = mid
        if cut is None or cut <= cursor + 60:
            cut = cursor + MAX_PART_SECS  # no usable silence — hard split
        chunks.append((cursor, cut))
        cursor = cut
    chunks.append((cursor, total))
    return chunks


def transcribe_api(wav):
    total = ffmpeg_tools.duration_of(wav)
    if total <= MAX_PART_SECS:
        return _api_one(wav)

    # long video → split on silence, transcribe parts, stitch with offsets
    tmp_dir = os.path.dirname(wav)
    base = os.path.splitext(os.path.basename(wav))[0]
    segments = []
    for i, (start, end) in enumerate(_plan_chunks(wav, total)):
        part = os.path.join(tmp_dir, f"{base}_part{i}.wav")
        ffmpeg_tools.run([ffmpeg(), "-y", "-ss", f"{start:.2f}", "-i", wav,
                          "-t", f"{end - start:.2f}", "-c", "copy", part], timeout=600)
        try:
            for seg in _api_one(part):
                seg["start"] += start
                seg["end"] += start
                for w in seg.get("words", []):
                    w["start"] += start
                    w["end"] += start
                segments.append(seg)
        finally:
            try:
                os.remove(part)
            except OSError:
                pass
    return segments


_MODEL_LOCK = threading.Lock()
_MODEL_CACHE = {}
_CUDA_UNUSABLE = False


def _cpu_threads():
    env = os.environ.get("CB_WHISPER_THREADS", "").strip()
    if env.isdigit() and int(env) > 0:
        return int(env)
    n = os.cpu_count() or 4
    # Hyperthreaded laptop CPUs (e.g. 4C/8T) thrash OpenMP above physical core count.
    return max(1, min(4, n // 2 if n >= 4 else n))


def _load_whisper_model():
    global _CUDA_UNUSABLE
    from faster_whisper import WhisperModel
    name = CONFIG["whisper_model"]
    pref = (os.environ.get("CB_WHISPER_DEVICE") or "auto").strip().lower()
    threads = _cpu_threads()
    with _MODEL_LOCK:
        if pref in ("auto", "cuda") and not _CUDA_UNUSABLE:
            try:
                import ctranslate2
                if ctranslate2.get_cuda_device_count() > 0:
                    supported = set(ctranslate2.get_supported_compute_types("cuda"))
                    for ctype in ("int8_float16", "float16", "int8_float32", "int8", "float32"):
                        if ctype not in supported:
                            continue
                        key = (name, "cuda", ctype, 0)
                        if key in _MODEL_CACHE:
                            return _MODEL_CACHE[key], "cuda"
                        try:
                            m = WhisperModel(name, device="cuda", compute_type=ctype)
                            _MODEL_CACHE[key] = m
                            return m, "cuda"
                        except Exception:
                            continue
                    _CUDA_UNUSABLE = True
            except Exception:
                _CUDA_UNUSABLE = True
        key = (name, "cpu", "int8", threads)
        if key not in _MODEL_CACHE:
            _MODEL_CACHE[key] = WhisperModel(name, device="cpu", compute_type="int8",
                                             cpu_threads=threads)
        return _MODEL_CACHE[key], "cpu"


def _run_whisper(model, wav, vad_filter):
    beam = max(1, int(os.environ.get("CB_WHISPER_BEAM", "2") or 2))
    kw = {"word_timestamps": True, "beam_size": beam, "condition_on_previous_text": False}
    if vad_filter:
        kw["vad_filter"] = True
        kw["vad_parameters"] = {"min_silence_duration_ms": 500}
    segments_iter, _info = model.transcribe(wav, **kw)
    out = []
    for s in segments_iter:
        seg = {"start": s.start, "end": s.end, "text": s.text.strip(),
               "words": [{"word": w.word.strip(), "start": w.start, "end": w.end}
                         for w in (s.words or []) if w.word.strip()]}
        if seg["text"]:
            out.append(seg)
    return out


def transcribe_local(wav):
    global _CUDA_UNUSABLE
    vad = os.environ.get("CB_WHISPER_VAD", "1").strip().lower() not in ("0", "off", "false")
    model, dev = _load_whisper_model()
    try:
        out = _run_whisper(model, wav, vad_filter=vad)
    except Exception:
        if dev == "cuda":
            _CUDA_UNUSABLE = True
            model, _ = _load_whisper_model()
            out = _run_whisper(model, wav, vad_filter=vad)
        else:
            raise
    if not out and vad:
        out = _run_whisper(model, wav, vad_filter=False)
    return out


def transcribe_heuristic(wav):
    """No transcription engine available — speech blocks without words (captions fall back)."""
    return [{"start": s["start"], "end": s["end"], "text": "", "words": []}
            for s in ffmpeg_tools.speech_segments(wav)]


def transcribe(wav, mode):
    if mode == "api":
        return transcribe_api(wav)
    if mode == "local":
        return transcribe_local(wav)
    return transcribe_heuristic(wav)


def transcribe_cached(wav, mode, source=None):
    """Transcribe once per source file/mode. A 68-minute episode costs six API calls
    the first time; a re-run or a second engine pass must not pay for them again.

    The key is the ORIGINAL source, not the per-job temp wav, so a new job on the
    same video hits the cache. Passing only a wav still works."""
    try:
        key_path = source or wav
        stat = os.stat(key_path)
        tgt = _target() if mode == "api" else None
        stamp = (tgt["base"] + "|" + tgt["model"]) if tgt else str(CONFIG.get("whisper_model"))
        raw = (f"{os.path.abspath(key_path)}|{stat.st_size}|{int(stat.st_mtime)}|"
               f"{mode}|{stamp}")
        key = hashlib.sha1(raw.encode("utf-8", "replace")).hexdigest()[:20]
    except OSError:
        return transcribe(wav, mode)
    folder = os.path.join(CONFIG["data_dir"], "cache")
    path = os.path.join(folder, f"stt-{key}.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list) and data:
            return data
    except (OSError, ValueError):
        pass
    segments = transcribe(wav, mode)
    if segments:
        try:
            os.makedirs(folder, exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(segments, f, ensure_ascii=False)
            os.replace(tmp, path)
        except OSError:
            pass
    return segments
