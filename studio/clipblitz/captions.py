"""Caption engine v3 — Reels Factory kinetic word-by-word ASS captions.

Ten presets with active-word highlight + spring overshoot, automatic keyword
emphasis (numbers, currency, exclamations, power words), smart balanced wrap,
real BorderStyle=3 boxes/pills, and Shorts/Reels UI safe-zone margins.

Word timings come from Whisper or source captions; without them a steady
block fallback still renders cleanly.
"""

import re

# ASS colours are &HAABBGGRR (BGR order, 00 = opaque, FF = transparent)
def _c(hex_rgb, alpha=0x00):
    h = hex_rgb.lstrip("#")
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha:02X}{b.upper()}{g.upper()}{r.upper()}"


# PlayRes canvas matches the render: 1080x1920 vertical
W, H = 1080, 1920

# Safe margins clear Reels/Shorts right-side icon rail and bottom chrome.
MARGIN_L = 80
MARGIN_R = 110

_NUM_RE = re.compile(r"[\d$£€₹%+]")
_STRONG_PUNCT_RE = re.compile(r"[!?]")
_EMPHASIS_WORDS = {
    "never", "always", "every", "secret", "truth", "actually", "literally",
    "insane", "crazy", "viral", "worst", "best", "first", "last", "only",
    "stop", "watch", "wait", "win", "won", "winner", "crash", "crashed",
    "out", "lead", "ahead", "final", "championship", "title", "billion",
    "million", "impossible", "mistake", "warning", "dead", "fast", "huge",
    "shock", "shocked", "breaking", "legend", "record", "king", "god",
}

PRESETS = {
    "wordpop": {
        "name": "Word Pop",
        "desc": "Kinetic uppercase chunks with electric lime active-word pop.",
        "font": "Impact", "size": 94, "primary": "#FFFFFF", "accent": "#B6FF3C",
        "dim": "#E6E6E6", "outline": "#000000", "outline_w": 6, "shadow": 4,
        "box": False, "chunk": 3, "effect": "active_pop", "upper": True,
        "margin_v": 340, "bold": 1, "spacing": 1,
        "sample_bg": "#07060D", "sample_color": "#B6FF3C",
    },
    "goldbold": {
        "name": "Bold Gold",
        "desc": "Signature gold active-word punch with crisp white context.",
        "font": "Impact", "size": 96, "primary": "#FFFFFF", "accent": "#FFD43B",
        "dim": "#EAEAEA", "outline": "#000000", "outline_w": 6, "shadow": 4,
        "box": False, "chunk": 3, "effect": "active_pop", "upper": True,
        "margin_v": 340, "bold": 1, "spacing": 1,
        "sample_bg": "#07060D", "sample_color": "#FFD43B",
    },
    "pill": {
        "name": "Viral Pill",
        "desc": "Translucent dark box with bright yellow active-word highlight.",
        "font": "Arial Black", "size": 74, "primary": "#FFFFFF", "accent": "#FFE033",
        "dim": "#E2E2E2", "outline": "#08080C", "outline_alpha": 0x45,
        "outline_w": 14, "shadow": 0, "box": True, "chunk": 3,
        "effect": "active_pill", "upper": True, "margin_v": 340, "bold": 1,
        "spacing": 0, "sample_bg": "#08080C", "sample_color": "#FFE033",
    },
    "punch": {
        "name": "Punch Impact",
        "desc": "Fast trailer-cut bursts that punch in on every beat word.",
        "font": "Impact", "size": 106, "primary": "#FFFFFF", "accent": "#FF5C38",
        "accent_alt": "#B6FF3C", "dim": "#EFEFEF", "outline": "#000000",
        "outline_w": 7, "shadow": 5, "box": False, "chunk": 2,
        "effect": "active_punch", "upper": True, "margin_v": 360, "bold": 1,
        "spacing": 2, "sample_bg": "#07060D", "sample_color": "#FF5C38",
    },
    "reel": {
        "name": "Reel Clean",
        "desc": "Clean modern reel captions with subtle active-word emphasis.",
        "font": "Bahnschrift", "size": 72, "primary": "#FFFFFF", "accent": "#FFE066",
        "dim": "#D8DCE2", "outline": "#000000", "outline_w": 4, "shadow": 3,
        "box": False, "chunk": 4, "effect": "active_clean", "upper": False,
        "margin_v": 340, "bold": 1, "spacing": 0,
        "sample_bg": "#0B0D12", "sample_color": "#FFFFFF",
    },
    "cinema": {
        "name": "Cinema Editorial",
        "desc": "Refined film subtitles with warm gold keyword highlights.",
        "font": "Bahnschrift", "size": 64, "primary": "#F6F3EC", "accent": "#F2C14E",
        "dim": "#DEDAD2", "outline": "#000000", "outline_w": 3, "shadow": 4,
        "box": False, "chunk": 5, "effect": "editorial", "upper": True,
        "margin_v": 310, "bold": 1, "spacing": 3,
        "sample_bg": "#0C0C0E", "sample_color": "#F2C14E",
    },
    "minimal": {
        "name": "Minimal White",
        "desc": "Clean refined white — lets cinematic footage breathe.",
        "font": "Segoe UI", "size": 64, "primary": "#FFFFFF", "accent": "#FFFFFF",
        "outline": "#000000", "outline_w": 3, "shadow": 3,
        "box": False, "chunk": 5, "effect": "fade_clean", "upper": False,
        "margin_v": 290, "bold": 0, "spacing": 0,
        "sample_bg": "#111111", "sample_color": "#FFFFFF",
    },
    "karaoke": {
        "name": "Karaoke Gold",
        "desc": "Smooth golden fill sweep that tracks your spoken voice.",
        "font": "Arial Black", "size": 76, "primary": "#FFD700", "secondary": "#FFFFFF",
        "outline": "#000000", "outline_w": 5, "shadow": 3,
        "box": False, "chunk": 6, "effect": "karaoke", "upper": False,
        "margin_v": 340, "bold": 1, "spacing": 0,
        "sample_bg": "#000000", "sample_color": "#FFD700",
    },
    "neon": {
        "name": "Neon Pulse",
        "desc": "Electric green active-word pop with subtle kinetic energy.",
        "font": "Impact", "size": 90, "primary": "#FFFFFF", "accent": "#39FF14",
        "dim": "#E0FFE0", "outline": "#003300", "outline_w": 4, "shadow": 4,
        "box": False, "chunk": 3, "effect": "neon_pulse", "upper": True,
        "margin_v": 340, "bold": 1, "spacing": 1,
        "sample_bg": "#001a00", "sample_color": "#39FF14",
    },
    "box": {
        "name": "Classic Box",
        "desc": "Crisp bold white on a real opaque dark box — max legibility.",
        "font": "Arial Black", "size": 70, "primary": "#FFFFFF", "accent": "#FFE033",
        "outline": "#000000", "outline_alpha": 0x20, "outline_w": 12, "shadow": 0,
        "box": True, "chunk": 4, "effect": "none", "upper": False,
        "margin_v": 330, "bold": 1, "spacing": 0,
        "sample_bg": "#000000", "sample_color": "#FFFFFF",
    },
}

DEFAULT_STYLE = "wordpop"


def _fmt(t):
    """ASS timestamp: h:mm:ss.cc"""
    cs = max(0, int(round(t * 100)))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _clean_word(word, upper=False):
    text = (word or "").replace("{", "").replace("}", "").replace("\n", " ").strip()
    return text.upper() if upper else text


def _is_keyword(word):
    """Heuristic keyword detector (numbers, currency, exclamations, punch words)."""
    raw = (word or "").strip()
    if not raw:
        return False
    if _NUM_RE.search(raw) or _STRONG_PUNCT_RE.search(raw):
        return True
    stripped = re.sub(r"[^A-Za-z']", "", raw).lower()
    return stripped in _EMPHASIS_WORDS


def chunk_words(words, max_len, max_chars=None, pause=0.6, break_on_punct=True):
    """Group words into caption chunks: break on punctuation, word count, a line that
    has grown too wide to read, or a pause in speech.

    A chunk nobody can read in the time it is on screen is a defect, not a style: the
    width cap keeps three long words ("CONGRATULATIONS TRANSFORMATION EVERYBODY") off a
    1080-wide frame, and the pause split stops a caption hanging on through silence.
    Both are deterministic, so one transcript always cuts the same way.
    """
    if max_chars is None:
        max_chars = max(18, int(max_len) * 13)
    chunks, cur, chars = [], [], 0
    for w in words:
        word = w.get("word") or ""
        if cur and (w.get("start", 0) - cur[-1].get("end", 0)) > pause:
            chunks.append(cur)
            cur, chars = [], 0
        add = len(word) + (1 if cur else 0)
        if cur and (len(cur) >= max_len or chars + add > max_chars):
            chunks.append(cur)
            cur, chars = [], 0
            add = len(word)
        cur.append(w)
        chars += add
        if break_on_punct and word[-1:] in ".!?…,;:":
            chunks.append(cur)
            cur, chars = [], 0
    if cur:
        chunks.append(cur)
    return chunks


def _style_line(p, size_scale, position):
    size = max(28, int(p["size"] * float(size_scale or 1.0)))
    if position == "middle":
        alignment = 5
        margin_v = int(p["margin_v"] * 0.5)
    elif position == "top":
        alignment = 8
        margin_v = 240
    else:
        alignment = 2
        margin_v = int(p["margin_v"])
    outline = p["outline_w"]
    is_box = bool(p.get("box"))
    border_style = 3 if is_box else 1
    out_alpha = int(p.get("outline_alpha", 0x00))
    shadow = 0 if is_box else int(p.get("shadow", 3))
    spacing = int(p.get("spacing", 0))
    secondary = p.get("secondary", p["primary"])
    # BackColour is used by BorderStyle=3 as the opaque/translucent box fill in libass
    # AND by BorderStyle=1 as the drop shadow colour.
    back_col = _c(p["outline"], out_alpha) if is_box else "&H96000000"
    outline_col = _c(p["outline"], out_alpha)
    return (f"Style: Cap,{p['font']},{size},{_c(p['primary'])},{_c(secondary)},{outline_col},"
            f"{back_col},{p['bold']},0,0,0,100,100,{spacing},0,{border_style},{outline},{shadow},"
            f"{alignment},{MARGIN_L},{MARGIN_R},{margin_v},1")


def _event(t0, t1, text):
    return f"Dialogue: 0,{_fmt(t0)},{_fmt(t1)},Cap,,0,0,0,,{text}"


def _clamp_events(events, minimum=0.06):
    """One caption at a time. Never emit overlapping events so libass cannot
    double-print two subtitles over the same frame."""
    ordered = sorted((float(a), float(b), text) for a, b, text in events)
    out, prev_end = [], 0.0
    for a, b, text in ordered:
        a = max(a, prev_end)
        if b < a + minimum:
            b = a + minimum
        out.append((a, b, text))
        prev_end = b
    return out


def _pop_tags(scale_from=88, scale_peak=114, scale_end=100, t_peak=58, t_settle=135):
    """Crisp anticipation -> overshoot -> settle ASS transform."""
    return (rf"{{\fscx{scale_from}\fscy{scale_from}"
            rf"\t(0,{t_peak},0.55,\fscx{scale_peak}\fscy{scale_peak})"
            rf"\t({t_peak},{t_settle},1.35,\fscx{scale_end}\fscy{scale_end})}}")


def _render_active_chunk(chunk, active_idx, p, accent_hex, chunk_idx, effect):
    """Build one ASS Dialogue text showing the chunk with `active_idx` highlighted."""
    upper = bool(p.get("upper", False))
    dim_col = _c(p.get("dim", p["primary"]))
    acc_col = _c(accent_hex)
    base_col = _c(p["primary"])
    parts = []
    for wi, w in enumerate(chunk):
        txt = _clean_word(w["word"], upper=upper)
        if not txt:
            continue
        is_act = (wi == active_idx)
        is_kw = _is_keyword(w["word"])
        if effect == "active_pill":
            # Keep uniform scale and avoid \r inside BorderStyle=3 so libass
            # renders ONE seamless pill box instead of overlapping dark seams.
            col = acc_col if (is_act or is_kw) else dim_col
            parts.append(rf"{{\c{col}}}{txt}")
        elif effect == "active_clean":
            if is_act:
                parts.append(rf"{{\c{acc_col}\fscx105\fscy105}}{txt}{{\r}}")
            elif is_kw:
                parts.append(rf"{{\c{acc_col}}}{txt}{{\r}}")
            else:
                parts.append(rf"{{\c{dim_col}}}{txt}{{\r}}")
        elif effect == "neon_pulse":
            if is_act:
                parts.append(
                    rf"{{\c{acc_col}\3c{_c('#005500')}\bord5\blur1.2"
                    rf"\fscx96\fscy96\t(0,55,0.5,\fscx115\fscy115)\t(55,130,1.4,\fscx104\fscy104)}}{txt}{{\r}}"
                )
            else:
                parts.append(rf"{{\c{dim_col}}}{txt}{{\r}}")
        elif effect == "active_punch":
            if is_act:
                parts.append(
                    rf"{{\c{acc_col}\fscx90\fscy90"
                    rf"\t(0,50,0.5,\fscx120\fscy120)\t(50,125,1.4,\fscx105\fscy105)}}{txt}{{\r}}"
                )
            elif is_kw:
                parts.append(rf"{{\c{acc_col}}}{txt}{{\r}}")
            else:
                parts.append(rf"{{\c{base_col}}}{txt}{{\r}}")
        else:  # active_pop
            if is_act:
                parts.append(
                    rf"{{\c{acc_col}\fscx94\fscy94"
                    rf"\t(0,55,0.55,\fscx116\fscy116)\t(55,135,1.35,\fscx104\fscy104)}}{txt}{{\r}}"
                )
            elif is_kw:
                parts.append(rf"{{\c{acc_col}}}{txt}{{\r}}")
            else:
                parts.append(rf"{{\c{dim_col}}}{txt}{{\r}}")

    line = " ".join(parts)
    if effect == "active_punch":
        # Tiny vertical kick on the whole chunk for trailer-style impact
        return r"{\fscx94\fscy94\t(0,65,0.6,\fscx104\fscy104)\t(65,140,1.3,\fscx100\fscy100)}" + line
    return line


def _build_chunk_events(chunks, p, effect, beat_times=None):
    """Turn word chunks into non-overlapping ASS (t0, t1, text) events."""
    events = []
    upper = bool(p.get("upper", False))
    accent_main = p.get("accent", p["primary"])
    accent_alt = p.get("accent_alt", accent_main)

    if effect == "karaoke":
        for chunk in chunks:
            t0, t1 = chunk[0]["start"], chunk[-1]["end"]
            parts = "".join(
                rf"{{\kf{max(1, int(round((w['end'] - w['start']) * 100)))}}}{_clean_word(w['word'], upper)} "
                for w in chunk
            )
            events.append((t0, t1, r"{\k0}" + parts.rstrip()))
        return events

    if effect in ("active_pop", "active_pill", "active_punch", "active_clean", "neon_pulse"):
        beats = [float(b) for b in (beat_times or [])]
        for ci, chunk in enumerate(chunks):
            c_start = float(chunk[0]["start"])
            c_end = float(chunk[-1]["end"])
            # Hold the last word slightly through a short trailing gap (max 0.22s),
            # never crossing into the next chunk.
            next_start = float(chunks[ci + 1][0]["start"]) if ci + 1 < len(chunks) else c_end + 0.18
            hold_end = min(c_end + 0.22, max(c_end, next_start - 0.01))
            for wi, w in enumerate(chunk):
                wt0 = max(c_start, float(w["start"]))
                wt1 = float(chunk[wi + 1]["start"]) if wi + 1 < len(chunk) else hold_end
                if wt1 > next_start and ci + 1 < len(chunks):
                    wt1 = max(wt0 + 0.03, next_start)
                if wt1 <= wt0 + 0.02:
                    wt1 = wt0 + 0.06
                on_beat = any(abs(wt0 - bt) <= 0.18 for bt in beats)
                acc = accent_alt if (effect == "active_punch" and (on_beat or ci % 2 == 1)) else accent_main
                # First frame of chunk gets subtle whole-chunk pop-in
                prefix = ""
                if wi == 0 and effect in ("active_pop", "neon_pulse"):
                    prefix = r"{\fscx92\fscy92\t(0,60,0.55,\fscx103\fscy103)\t(60,120,1.3,\fscx100\fscy100)}"
                txt = _render_active_chunk(chunk, wi, p, acc, ci, effect)
                events.append((wt0, wt1, prefix + txt))
        return events

    if effect == "editorial":
        acc_col = _c(accent_main)
        for chunk in chunks:
            t0, t1 = chunk[0]["start"], chunk[-1]["end"]
            parts = []
            for w in chunk:
                cw = _clean_word(w["word"], upper=upper)
                if not cw:
                    continue
                if _is_keyword(w["word"]):
                    parts.append(rf"{{\c{acc_col}}}{cw}{{\r}}")
                else:
                    parts.append(cw)
            events.append((t0, t1, r"{\fad(80,60)}" + " ".join(parts)))
        return events

    # Classic box / minimal / fallback
    for i, chunk in enumerate(chunks):
        t0, t1 = chunk[0]["start"], chunk[-1]["end"]
        text = " ".join(_clean_word(w["word"], upper=upper) for w in chunk)
        if effect == "fade_clean":
            text = r"{\fad(65,55)}" + text
        elif effect == "pop":
            text = _pop_tags() + text
        if p.get("box"):
            text = r"{\bord" + str(p["outline_w"]) + "}" + text
        events.append((t0, t1, text))
    return events


def build_ass(words, window, style_id, size_scale, position, out_path, margin_v=None,
              chunk=None, break_on_punct=True, beat_times=None):
    """words: [{word,start,end}] absolute times; window: (start, end) of the clip."""
    p = dict(PRESETS.get(style_id, PRESETS[DEFAULT_STYLE]))
    if margin_v is not None:
        p["margin_v"] = int(margin_v)
    if chunk is not None:
        # Live speech does not have studio-clean word gaps. Keep an explicit override.
        p["chunk"] = max(2, int(chunk))
    w0, w1 = window
    inside = [w for w in words if w["end"] > w0 and w["start"] < w1]
    if not inside:  # no word timings — one steady block so captions still render
        inside = [{"word": " ", "start": w0, "end": w1}]

    rel = [{"word": w["word"], "start": max(w["start"] - w0, 0.0),
            "end": min(w["end"] - w0, w1 - w0)} for w in inside]
    rel = [w for w in rel if w["end"] > w["start"]]
    # Preserve transcript word order while enforcing monotonic timestamps so
    # overlapping Whisper words (e.g. both clamped to 0.0) never swap chunks.
    prev_s = 0.0
    for w in rel:
        if w["start"] < prev_s:
            w["start"] = prev_s
        if w["end"] < w["start"] + 0.04:
            w["end"] = w["start"] + 0.04
        prev_s = w["start"]

    chunks = chunk_words(rel, p["chunk"], break_on_punct=break_on_punct)
    events = _build_chunk_events(chunks, p, p.get("effect", "none"), beat_times=beat_times)
    min_hold = 0.06 if p.get("effect", "").startswith(("active_", "neon_")) else 0.18
    events = _clamp_events(events, minimum=min_hold)

    header = f"""[Script Info]
Title: ClipBlitz captions
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
{_style_line(p, size_scale, position)}

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    with open(out_path, "w", encoding="utf-8-sig") as f:
        f.write(header + "\n".join(_event(*event) for event in events) + "\n")
    return out_path


def styles_for_api():
    return [{"id": k, "name": p["name"], "desc": p["desc"],
             "sample_color": p["sample_color"], "sample_bg": p["sample_bg"]}
            for k, p in PRESETS.items()]
