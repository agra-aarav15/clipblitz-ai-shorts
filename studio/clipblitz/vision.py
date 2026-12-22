"""Optional local vision helpers for reframing.

Nothing here is required for the studio to run. OpenCV is used when it is
available for face-aware crop placement; without it the renderer falls back to
the centre crop. No model, no cloud call, no network.

Frames are extracted by the bundled ffmpeg at 480px wide, so OpenCV never has to
seek through a long source and detection stays fast on a laptop.
"""

import os
import shutil
import subprocess
import tempfile
import threading

try:  # optional on purpose
    import cv2  # type: ignore
    import numpy as np  # type: ignore
except Exception:  # pragma: no cover - the normal fallback path
    cv2 = None
    np = None

from .config import ffmpeg, ffprobe
from . import ffmpeg_tools

_VISION_LOCK = threading.Lock()
_VISION_CACHE = {}


def _cache_key(kind, src, start, end, samples):
    try:
        st = os.stat(src)
        return (kind, os.path.abspath(src), st.st_size, int(st.st_mtime_ns),
                round(float(start), 2), round(float(end), 2), int(samples))
    except OSError:
        return None


def available():
    return cv2 is not None and np is not None


def _even(n):
    return int(n) - (int(n) % 2)


def _probe_size(src):
    return ffmpeg_tools._video_size(src)


def _detectors():
    if cv2 is None:
        return None, None
    base = getattr(cv2, "data", None)
    haar = getattr(base, "haarcascades", "") if base else ""
    frontal_path = os.path.join(haar, "haarcascade_frontalface_default.xml")
    profile_path = os.path.join(haar, "haarcascade_profileface.xml")
    frontal = cv2.CascadeClassifier(frontal_path) if os.path.isfile(frontal_path) else None
    profile = cv2.CascadeClassifier(profile_path) if os.path.isfile(profile_path) else None
    if frontal is not None and frontal.empty():
        frontal = None
    if profile is not None and profile.empty():
        profile = None
    return frontal, profile


def _frames(src, start, end, count, width=1280, max_span=12.0):
    """Extract a few small frames with ffmpeg. Returns [(path, w, h)].

    Pass max_span=None to sample evenly across the entire clip window (used by
    focus_path so tracking never freezes after 12 seconds!).
    """
    if not src or not os.path.isfile(src):
        return []
    duration = max(0.2, float(end) - float(start))
    span = duration if max_span is None else min(duration, float(max_span))
    rate = max(0.25, min(4.0, count / max(0.2, span)))
    tmp = tempfile.mkdtemp(prefix="cb_faces_")
    pattern = os.path.join(tmp, "f_%02d.jpg")
    # 480px was too small for a corner webcam: a face that is ~120px in a 1080p
    # source becomes ~30px here, right at the Haar detector's floor. 960-1280px
    # keeps small webcams detectable; 480-640px is plenty for full-body focus/captions.
    cmd = [ffmpeg(), "-v", "error", "-nostdin", "-ss", f"{max(0.0, float(start)):.3f}",
           "-i", src, "-t", f"{span:.3f}",
           "-vf", f"fps={rate:.3f},scale={int(width)}:-2", "-frames:v", str(max(1, count)),
           "-q:v", "3", pattern]
    try:
        subprocess.run(cmd, capture_output=True, timeout=90)
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        return []
    out = []
    for name in sorted(os.listdir(tmp)):
        path = os.path.join(tmp, name)
        img = cv2.imread(path) if cv2 is not None else None
        if img is not None:
            h, w = img.shape[:2]
            out.append((path, w, h))
    if not out:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def face_crop_x(src, start, end, samples=4, target_ratio=9 / 16):
    """Return a source-pixel x offset for a 9:16 crop that follows faces.

    Returns None when OpenCV is missing, the file cannot be opened, or no face is
    found. A caller must treat None as "use the centre crop".
    """
    if cv2 is None or not src or not os.path.isfile(src):
        return None
    frontal, profile = _detectors()
    if frontal is None and profile is None:
        return None
    src_w, src_h = _probe_size(src)
    if src_w <= 0 or src_h <= 0:
        return None
    frames = _frames(src, start, end, max(2, int(samples or 4)))
    if not frames:
        return None
    xs, weights = [], []
    try:
        for path, fw, fh in frames:
            img = cv2.imread(path)
            if img is None:
                continue
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            boxes = []
            kw = dict(scaleFactor=1.10, minNeighbors=4,
                      minSize=(max(20, fw // 32), max(20, fh // 32)))
            if frontal is not None:
                boxes += [tuple(int(v) for v in b) for b in frontal.detectMultiScale(gray, **kw)]
            if profile is not None:
                boxes += [tuple(int(v) for v in b) for b in profile.detectMultiScale(gray, **kw)]
                flipped = cv2.flip(gray, 1)
                for x, y, w, h in profile.detectMultiScale(flipped, **kw):
                    boxes.append((int(fw - x - w), int(y), int(w), int(h)))
            for x, y, w, h in boxes:
                area = w * h
                if area < fw * fh * 0.003:
                    continue
                xs.append(x + w / 2.0)
                weights.append(area)
        if not xs:
            return None
        total = sum(weights) or 1.0
        centre_scaled = sum(x * w for x, w in zip(xs, weights)) / total
        # Reconstruct the intended 9:16 crop in the scaled frame, then map its
        # left edge back to source pixels.
        fw = frames[0][1]
        fh = frames[0][2]
        crop_w_scaled = min(fw, _even(fh * target_ratio))
        left_scaled = max(0.0, min(fw - crop_w_scaled, centre_scaled - crop_w_scaled / 2.0))
        crop_w_src = min(src_w, _even(src_h * target_ratio))
        left_src = left_scaled * (src_w / float(fw))
        return _even(max(0, min(src_w - crop_w_src, int(round(left_src)))))
    except Exception:
        return None
    finally:
        for path, _w, _h in frames:
            try:
                os.remove(path)
            except OSError:
                pass
        try:
            shutil.rmtree(os.path.dirname(frames[0][0]), ignore_errors=True)
        except Exception:
            pass


_YUNET = None
_YUNET_FAILED = False


def _yunet_boxes(img):
    """YuNet DNN faces in normalized coordinates, or [] if unavailable.

    Haar alone misses a small, downward-looking corner webcam often enough that
    it produced clips whose "face" card was a game character. YuNet is a 228 KB
    ONNX model bundled with the app; it finds both the game face and the webcam,
    and the corner-cluster logic then keeps the streamer.
    """
    global _YUNET, _YUNET_FAILED
    if cv2 is None or img is None or _YUNET_FAILED:
        return []
    if _YUNET is None:
        model = os.path.join(os.path.dirname(__file__), "models",
                             "face_detection_yunet_2023mar.onnx")
        if not os.path.isfile(model) or not hasattr(cv2, "FaceDetectorYN"):
            _YUNET_FAILED = True
            return []
        try:
            _YUNET = cv2.FaceDetectorYN.create(model, "", (320, 320), 0.5, 0.3, 5000)
        except Exception:
            _YUNET_FAILED = True
            return []
    h, w = img.shape[:2]
    try:
        _YUNET.setInputSize((w, h))
        _, faces = _YUNET.detect(img)
    except Exception:
        return []
    if faces is None:
        return []
    out = []
    for f in faces:
        x, y, bw, bh = (float(v) for v in f[:4])
        score = float(f[-1])
        if score < 0.55 or bw < 8 or bh < 8:
            continue
        area = bw * bh
        if area < w * h * 0.0012:
            continue
        out.append((x / max(1.0, w), y / max(1.0, h),
                    bw / max(1.0, w), bh / max(1.0, h),
                    area / max(1.0, w * h)))
    return out


def _face_boxes(img, frontal, profile):
    """Return [(x, y, w, h, area)] in normalized frame coordinates."""
    if cv2 is None or img is None:
        return []
    fh, fw = img.shape[:2]
    # DNN first; Haar adds a second opinion. Both are clustered across frames.
    out = _yunet_boxes(img)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    boxes = []
    kw = dict(scaleFactor=1.10, minNeighbors=3,
              minSize=(max(16, fw // 32), max(16, fh // 32)))
    if frontal is not None:
        boxes += [tuple(int(v) for v in b) for b in frontal.detectMultiScale(gray, **kw)]
    if profile is not None:
        boxes += [tuple(int(v) for v in b) for b in profile.detectMultiScale(gray, **kw)]
        flipped = cv2.flip(gray, 1)
        for x, y, w, h in profile.detectMultiScale(flipped, **kw):
            boxes.append((int(fw - x - w), int(y), int(w), int(h)))
    for x, y, w, h in boxes:
        area = w * h
        if area < fw * fh * 0.0012:
            continue
        out.append((x / max(1.0, fw), y / max(1.0, fh),
                    w / max(1.0, fw), h / max(1.0, fh), area / max(1.0, fw * fh)))
    return out


def _region_face_boxes(img, frontal, profile, x0, y0, x1, y1):
    """Detect faces in a sub-rectangle, mapped back to full-frame coordinates.

    A 1920-wide webcam face is only ~90px; OpenCV's full-frame scan sometimes
    misses a small, downward-looking face even when it is obvious. Scanning the
    left and right halves gives the detector a much larger face relative to the
    image and is what finds Ray's bottom-left cam reliably.
    """
    if cv2 is None or img is None:
        return []
    h, w = img.shape[:2]
    left, top = max(0, int(w * x0)), max(0, int(h * y0))
    right, bottom = min(w, int(w * x1)), min(h, int(h * y1))
    if right - left < 40 or bottom - top < 40:
        return []
    sub = img[top:bottom, left:right]
    sw, sh = right - left, bottom - top
    out = []
    for x, y, bw, bh, area in _face_boxes(sub, frontal, profile):
        out.append(((x * sw + left) / max(1.0, w),
                    (y * sh + top) / max(1.0, h),
                    bw * sw / max(1.0, w), bh * sh / max(1.0, h),
                    area * (sw * sh) / max(1.0, w * h)))
    return out


def facecam_box(src, start, end, samples=6, detail=False):
    """Locate the streamer's face and return a padded crop box for a face inset.

    Live gaming frames are usually 16:9 with the webcam in a corner. A 9:16
    centre crop throws that corner away, which is exactly the wrong editorial
    choice for a reaction clip. This returns a normalized (x, y, w, h) around the
    largest stable face, padded to include the webcam frame. None means the caller
    should keep the normal vertical crop.
    """
    if cv2 is None or not src or not os.path.isfile(src):
        return None
    frontal, profile = _detectors()
    if frontal is None and profile is None:
        return None
    frames = _frames(src, start, end, max(3, int(samples or 6)))
    if not frames:
        return None
    def in_corner(b):
        cx, cy = b[0] + b[2] / 2.0, b[1] + b[3] / 2.0
        return (cx < 0.35 or cx > 0.65 or cy < 0.35 or cy > 0.65)

    # Cluster every face seen across the sampled frames. The webcam face is
    # present in nearly every frame at roughly the same place; a game character
    # face can be bigger, but it usually moves and only appears in a few frames.
    # This is what s18 needs: a giant game character in the centre and Kai's
    # small webcam in the corner. Picking the biggest face per frame selected the
    # game character, and the median then threw the webcam away.
    clusters = []
    all_boxes = []
    try:
        for fi, (path, _fw, _fh) in enumerate(frames):
            img = cv2.imread(path)
            faces = _face_boxes(img, frontal, profile)
            # Small corner webcams are sometimes missed by the full-frame scan.
            # Scan the two side bands too; cluster dedupes the duplicates.
            faces += _region_face_boxes(img, frontal, profile, 0.0, 0.0, 0.55, 1.0)
            faces += _region_face_boxes(img, frontal, profile, 0.45, 0.0, 1.0, 1.0)
            all_boxes.extend(faces)
            corner = [b for b in faces if in_corner(b)]
            for b in (corner or faces):
                cx, cy = b[0] + b[2] / 2.0, b[1] + b[3] / 2.0
                hit = None
                for c in clusters:
                    if abs(cx - c["cx"]) < 0.12 and abs(cy - c["cy"]) < 0.16:
                        hit = c
                        break
                if hit is None:
                    hit = {"cx": cx, "cy": cy, "boxes": [], "frames": set(),
                           "corner": bool(in_corner(b))}
                    clusters.append(hit)
                hit["boxes"].append(b)
                hit["frames"].add(fi)
                hit["cx"] = sum(x[0] + x[2] / 2.0 for x in hit["boxes"]) / len(hit["boxes"])
                hit["cy"] = sum(x[1] + x[3] / 2.0 for x in hit["boxes"]) / len(hit["boxes"])
        if not clusters:
            return None
        # Most frames wins. Only then prefer the larger face (a corner webcam is
        # often small; a one-frame game face must not steal the crop).
        def cluster_key(c):
            # A corner cluster is the streamer cam; a centre cluster is a game
            # face. Only fall back to the centre when no corner face exists.
            return (c["corner"], len(c["frames"]),
                    sum(b[4] for b in c["boxes"]) / len(c["boxes"]))
        chosen = max(clusters, key=cluster_key)
        found = chosen["boxes"]
        selected_areas = [b[4] for b in found]
        # Median stabilises a one-frame false positive without lagging a cut.
        med = [sorted(b[i] for b in found)[len(found) // 2] for i in range(4)]
        # The biggest face in a frame is the useful signal: a full-screen talking
        # head has a large face in most samples, while a game character face is a
        # one-frame outlier.
        coverage = (sorted(selected_areas)[len(selected_areas) // 2]
                    if selected_areas else 0.0)
        x, y, w, h = med
        cx, cy = x + w / 2.0, y + h / 2.0
        # The webcam frame is wider and taller than the detected face. These
        # multipliers cover a typical corner cam; the card later centre-crops it.
        # A 47px face inside a 960px frame is a ~120px webcam face in the 1080p
        # source. Pad generously to include the webcam frame; the old 2.8x box
        # clipped the streamer's shoulders and sometimes half the face.
        cw, ch = max(0.18, w * 3.8), max(0.22, h * 3.2)
        cw, ch = min(cw, 0.34), min(ch, 0.46)
        x0 = max(0.0, min(1.0 - cw, cx - cw / 2.0))
        y0 = max(0.0, min(1.0 - ch, cy - ch / 2.0))
        box = (round(x0, 4), round(y0, 4),
               round(min(cw, 1.0 - x0), 4), round(min(ch, 1.0 - y0), 4))
        return (box, round(coverage, 4)) if detail else box
    except Exception:
        return None
    finally:
        for path, _w, _h in frames:
            try:
                os.remove(path)
            except OSError:
                pass
        try:
            shutil.rmtree(os.path.dirname(frames[0][0]), ignore_errors=True)
        except Exception:
            pass


def _face_centres(img, frontal, profile, include_y=False):
    """Return [(centre_x_fraction, area_fraction)] (or with centre_y_fraction)
    for faces in one frame. Uses bundled YuNet DNN first with Haar fallback."""
    if cv2 is None or img is None:
        return []
    fh, fw = img.shape[:2]
    yunet = _yunet_boxes(img)
    out = []
    if yunet:
        for x, y, bw, bh, area in yunet:
            if area < 0.0022:
                continue
            cx = max(0.0, min(1.0, x + bw / 2.0))
            cy = max(0.0, min(1.0, y + bh * 0.46))  # eye-line bias for punch-ins
            out.append((cx, cy, area) if include_y else (cx, area))
        if out:
            return out
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    boxes = []
    kw = dict(scaleFactor=1.12, minNeighbors=3,
              minSize=(max(16, fw // 32), max(16, fh // 32)))
    if frontal is not None:
        boxes += [tuple(int(v) for v in b) for b in frontal.detectMultiScale(gray, **kw)]
    if profile is not None:
        boxes += [tuple(int(v) for v in b) for b in profile.detectMultiScale(gray, **kw)]
        flipped = cv2.flip(gray, 1)
        for x, y, w, h in profile.detectMultiScale(flipped, **kw):
            boxes.append((int(fw - x - w), int(y), int(w), int(h)))
    for x, y, w, h in boxes:
        area = w * h
        if area < fw * fh * 0.003:
            continue
        cx = (x + w / 2.0) / max(1.0, fw)
        cy = (y + h * 0.46) / max(1.0, fh)
        af = area / max(1.0, fw * fh)
        out.append((cx, cy, af) if include_y else (cx, af))
    return out


def _subject_centre(img):
    """Fallback when no face is detected: pick the 9:16 window with the strongest
    combined edge + colour-saliency signal, ignoring top/bottom UI bands and
    lightly preferring the centre rule-of-thirds zone. Keeps side-on racing cars
    and action subjects cleanly framed as one clear focal point."""
    if cv2 is None or img is None:
        return 0.5
    h, w = img.shape[:2]
    if h < 8 or w < 8:
        return 0.5
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 50, 150).astype("float32")
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    sat = hsv[:, :, 1].astype("float32")
    sal = edges * 1.0 + sat * 0.35
    sal[:int(h * 0.06)] = 0
    sal[int(h * 0.84):] = 0
    # Slight vertical emphasis on upper-middle action band.
    crop_w = max(2, int(h * 9 / 16))
    if crop_w >= w:
        return 0.5
    best, best_score = 0.5, -1.0
    for frac in (0.0, 0.125, 0.25, 0.375, 0.5, 0.625, 0.75, 0.875, 1.0):
        left = int(round((w - crop_w) * frac))
        left = max(0, min(w - crop_w, left))
        score = float(sal[:, left:left + crop_w].sum())
        score *= 1.0 - 0.10 * abs(frac - 0.5)
        if score > best_score:
            best, best_score = frac, score
    return best if best_score > 0 else 0.5


def focus_xy_path(src, start, end, samples=None):
    """Track one clear focal point across the full clip window.

    Returns [(t_rel, x_frac, y_frac), ...] using YuNet DNN + Haar fallback and
    saliency fallback for non-face shots (e.g., racing cars, action sequences).
    """
    if cv2 is None or not src or not os.path.isfile(src):
        return []
    duration = max(0.2, float(end) - float(start))
    if samples is None:
        samples = max(8, min(16, int(round(duration / 1.8))))
    key = _cache_key("focus_xy", src, start, end, samples)
    if key is not None:
        with _VISION_LOCK:
            hit = _VISION_CACHE.get(key)
        if hit is not None:
            return list(hit)
    frontal, profile = _detectors()
    # YuNet works even if Haar XMLs are missing; only bail if neither is present.
    frames = _frames(src, start, end, max(3, int(samples)), width=480, max_span=None)
    if not frames:
        return []
    raw_x, raw_y = [], []
    try:
        for path, _fw, _fh in frames:
            img = cv2.imread(path)
            faces = _face_centres(img, frontal, profile, include_y=True)
            if faces:
                # Largest face wins; break near-ties toward the centre.
                faces.sort(key=lambda f: (-f[2], abs(f[0] - 0.5)))
                raw_x.append(faces[0][0])
                raw_y.append(max(0.26, min(0.54, faces[0][1])))
            else:
                raw_x.append(_subject_centre(img))
                raw_y.append(0.42)
        # Median-of-three removes one-frame false detections without lagging pans.
        smooth_x, smooth_y = [], []
        for i in range(len(raw_x)):
            wx = raw_x[max(0, i - 1):i + 2]
            wy = raw_y[max(0, i - 1):i + 2]
            smooth_x.append(sorted(wx)[len(wx) // 2])
            smooth_y.append(sorted(wy)[len(wy) // 2])
        n = len(smooth_x)
        res = [(round(duration * i / max(1, n - 1), 3),
                round(smooth_x[i], 4), round(smooth_y[i], 4))
               for i in range(n)]
        if key is not None:
            with _VISION_LOCK:
                if len(_VISION_CACHE) > 256:
                    _VISION_CACHE.clear()
                _VISION_CACHE[key] = list(res)
        return res
    except Exception:
        return []
    finally:
        for path, _w, _h in frames:
            try:
                os.remove(path)
            except OSError:
                pass
        try:
            shutil.rmtree(os.path.dirname(frames[0][0]), ignore_errors=True)
        except Exception:
            pass


def focus_path(src, start, end, samples=None):
    """A smooth 9:16 crop path that follows the largest face or hero subject.

    Returns [(seconds_from_clip_start, centre_x_fraction), ...].
    """
    pts = focus_xy_path(src, start, end, samples=samples)
    return [(t, x) for t, x, _y in pts]


def _probe_duration(src):
    try:
        return max(0.0, float(ffmpeg_tools.duration_of(src)))
    except Exception:
        return 0.0


def _caption_lines_in_frame(img):
    """Conservative: bright glyphs with a dark edge, several on one centred line,
    in the lower part of the frame. Natural edges rarely produce that pattern."""
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    top, bottom = int(h * 0.40), int(h * 0.97)
    region = gray[top:bottom]
    if region.size == 0:
        return []
    found = []
    for source in (region, 255 - region):
        bright = source >= 190
        dark = cv2.dilate((source <= 70).astype("uint8"), np.ones((5, 5), "uint8"))
        strokes = (bright & (dark > 0)).astype("uint8")
        count, _, stats, centers = cv2.connectedComponentsWithStats(strokes)
        glyph_mask = np.zeros_like(strokes)
        glyphs = []
        min_glyph, max_glyph = h * 0.008, h * 0.07
        for i in range(1, count):
            x, y, cw, ch, area = stats[i]
            if not (min_glyph <= ch <= max_glyph and cw <= ch * 3 and area >= 6):
                continue
            glyph_mask[y:y + ch, x:x + cw] = 1
            glyphs.append((float(centers[i][0]), float(centers[i][1])))
        if len(glyphs) < 5:
            continue
        kernel = cv2.getStructuringElement(
            cv2.MORPH_RECT, (max(3, int(w * 0.05)), max(3, int(h * 0.006))))
        lines = cv2.morphologyEx(glyph_mask, cv2.MORPH_CLOSE, kernel)
        count, _, stats, _ = cv2.connectedComponentsWithStats(lines)
        for i in range(1, count):
            x, y, cw, ch, _area = stats[i]
            if not (h * 0.015 <= ch <= h * 0.10 and cw >= w * 0.25):
                continue
            if abs((x + cw / 2) - w / 2) > w * 0.15:
                continue
            inside = [gx for gx, gy in glyphs
                      if x <= gx <= x + cw and y <= gy <= y + ch]
            if len(inside) < 6 or (max(inside) - min(inside)) < cw * 0.6:
                continue
            found.append(((top + y) / h, (top + y + ch) / h))
    return found


def caption_band(src, samples=8):
    """Return (top, bottom) fractions of a burned-in caption band, or None.

    Runs only when OpenCV is present. Conservative on purpose: a false positive
    would move the studio's captions away from a clean source for no reason.
    """
    if cv2 is None or not src or not os.path.isfile(src):
        return None
    duration = _probe_duration(src)
    if duration <= 0:
        return None
    frames = _frames(src, 0.0, duration, max(4, int(samples or 8)), width=640)
    if not frames:
        return None
    try:
        rows = []
        for path, _w, _h in frames:
            img = cv2.imread(path)
            if img is not None:
                rows.append(_caption_lines_in_frame(img))
        if not rows:
            return None
        lines = [line for row in rows for line in row]
        if not lines:
            return None
        centre = float(np.median([(a + b) / 2 for a, b in lines]))
        hits = [[line for line in row if abs((line[0] + line[1]) / 2 - centre) <= 0.06]
                for row in rows]
        hit_frames = sum(1 for row in hits if row)
        if hit_frames < max(2, int(np.ceil(len(rows) * 0.4))):
            return None
        tops = [line[0] for row in hits for line in row]
        bottoms = [line[1] for row in hits for line in row]
        return round(float(np.percentile(tops, 10)), 3), round(float(np.percentile(bottoms, 90)), 3)
    except Exception:
        return None
    finally:
        for path, _w, _h in frames:
            try:
                os.remove(path)
            except OSError:
                pass
        try:
            shutil.rmtree(os.path.dirname(frames[0][0]), ignore_errors=True)
        except Exception:
            pass
