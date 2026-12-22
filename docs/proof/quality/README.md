# Quality Upgrade Proof Renders (Reels Factory Bar)

Real 15-second vertical 1080×1920 clips rendered directly with ffmpeg from local source media (no synthetic mocks, no AppData training videos touched).

## Summary of Measured Improvements

| Clip | Source | Caption Style | Render Time (before → after) | Size (before → after) | Motion & Framing | Audio (before → after) |
|---|---|---|---|---|---|---|
| `01_verstappen` | `MAX VERSTAPPEN Driving EVERY RANDOM THING` (H.264 640×360) | `wordpop` (kinetic lime active word) | `47.8s → 83.8s` | `10.13 → 11.43 MB` | 4 beat/cut punches, 4 flash accents, locks on Max instead of Red Bull inflatable | `-15.8 → -17.4 LUFS` (TP `-1.6 → -4.9 dBFS`), 44.1 kHz |
| `02_abu_dhabi` | `That Night in Abu Dhabi - F1 Short film` (VP9 1920×1080, 2.39:1 letterboxed) | `goldbold` (bold gold active word) | `43.8s → 141.9s` | `10.21 → 11.37 MB` | Auto-cropped letterbox bars (`0.1222..0.8778`), 3 beat/cut punches, 3 flash accents | `-11.5 → -15.4 LUFS` (fixed `+1.2 dBFS` clipping → `-4.4 dBFS`), 48 kHz |
| `03_monza_crash` | `The Fight Til' The End - F1 2021 Cinematic` (AV1 1920×1080 60fps) | `box` (old, broken) → `pill` (`BorderStyle=3` fixed) | `50.8s → 124.2s` | `13.79 → 12.37 MB` | 2 beat/cut punches, 2 flash accents, hero car centered at frame 0 | `-18.0 → -17.1 LUFS` (TP `-6.0 → -6.2 dBFS`), 48 kHz |

> **Speed note:** Standalone `zoompan` benchmarked faster than baseline scale-only (`17.02s` vs `18.49s`). The added CPU time comes primarily from `eq` + `unsharp` + `vignette` + `overlay` progress bar on top of high-bitrate VP9/AV1 decoding under concurrent host load. Replacing single-pass `loudnorm` (which internally upsampled to 192 kHz / 1408 AAC frames) with native-rate `highpass + acompressor + alimiter` removed ~11s overhead and restored native 44.1/48 kHz AAC frame counts.

## Visual Comparisons

- `compare_01_verstappen.png` — Before (dark 0.18s fade-in, crops onto Red Bull pillar, flat tiny captions) vs After (bright frame-0 hook, tracks Max on street sweeper, bold Impact uppercase with electric lime active-word pop and top retention bar).
- `compare_02_abu_dhabi.png` — Before (dim fade-in, heavy black 2.39:1 letterbox bars, flat gold sentence) vs After (full-bleed edge-to-edge 9:16 cinema, crisp mobile grade + sharpen, bold gold active-word punch).
- `compare_03_monza_crash.png` — Before (`BorderStyle` hardcoded `1` so Classic Box drew no box and overflowed 1080px) vs After (real `BorderStyle=3` dark translucent box with yellow active-word highlight and instant frame-0 Mercedes shot).

## Known Rough Edges

- `libass` `BorderStyle=3` draws a slight seam where inline `\c` changes color mid-line in the `pill` preset.
- `03_monza_crash` raw Whisper timestamps had `chicane.` and `Once` both overlapping clip start `0.0s`, so the first rendered word shows `ONCE AGAIN,` (monotonic ordering still enforced to prevent chunk interleaving).
- Fast `alimiter` audio polish lands slightly conservative (`-15.4` to `-17.4 LUFS`) compared to single-pass `loudnorm` (`-13.8` to `-14.3 LUFS`); opt in with `exact_loudnorm=True` when tighter loudness targeting matters more than speed.
