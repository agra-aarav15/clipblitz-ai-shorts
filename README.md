# ClipBlitz — AI Video Clipping Studio

<p align="center">
  <img src="studio/assets/logo.png" width="104" alt="ClipBlitz Studio" />
</p>

<p align="center">
  <img src="docs/shots/01-studio.png" width="900" alt="ClipBlitz Studio — One engine, ARGON" />
</p>

<p align="center">
  <b>One long video in. The clips that matter out.</b><br />
  Your own OpusClip — self-hosted, zero watermark, zero monthly fees, honest scores.
</p>

<p align="center">
  <a href="https://github.com/agra-aarav15/clipblitz-ai-shorts/releases/tag/v5.7.3"><b>Download v5.7.3 Release</b></a> ·
  <a href="studio/SETUP.md"><b>Setup &amp; Phone Guide</b></a> ·
  <a href="BEGINNER-GUIDE.md"><b>Absolute Beginner Guide</b></a> ·
  <a href="SETUP-YOUTUBE.md"><b>YouTube Auto-Post</b></a> ·
  <a href="CHANNEL-SETUP.md"><b>Channel Setup Kit</b></a> ·
  <a href="docs/archive/CHANNEL-LAUNCH-PLAN.md"><b>Launch Week Plan</b></a>
</p>

---

## What is this

ClipBlitz is an AI-powered video editor that turns podcasts, interviews, gaming sessions, and long YouTube videos into viral, vertical shorts ready for YouTube Shorts, TikTok, and Instagram Reels.

Unlike tools that blindly split videos every 30 seconds, ARGON treats a clip as a complete
spoken unit with a measured opening and ending:

1. **Anchor graph** — spoken hooks, story arcs, self-summary lines, measured peaks and
   cinematic beats become candidate windows at several sentence-aligned lengths.
2. **Edge model** — measures the first sentence (dangling conjunction, fragment, mid-sentence
   start) and the ending (last word, next word, real pause). A cut through a word scores 0.15;
   continuous speech is not a pause; a finished sentence keeps 0.5-0.8s of room.
3. **Exact-transcript judge** — an independent LLM reads the exact cut, rates it and names
   concrete defects. It never invents a timestamp.
4. **Non-compensatory gate + repair** — a great hook cannot save a dead ending or a clip that
   needs earlier context. Repairs are deterministic and re-measured.
5. **Coverage-aware podium** — the judge sees one candidate per time slice, and only
   viral/strong cuts are published. Two strong clips beat three with filler.

---

## The room

It is 2 a.m. A 34-minute interview is sitting on your drive. Somewhere in it is the
forty seconds that will make someone stop scrolling — the line where the guest finally
says the thing, the pause before the punchline, the look that turns a story into a
scene. You have watched the timeline. You know it is in there. You cannot find it.

ClipBlitz is the room where you find it. Not a dashboard, not a "content engine", not a
slot machine that spits out three vertical videos whether they are good or not. A
cutting desk. One long source on the left, a small podium of cuts on the right, and a
number under each cut that explains itself.

The light is low. The accent is one warm orange. The type is quiet until it has
something to say. The clips play before they are explained. The app does not celebrate
itself; it shows you the window, the transcript, the hook, the ending and the reason it
kept it. If it cannot defend the cut, it does not ship the cut.

That is the whole product.

## The feel

**Obsidian, paper and heat.** Near-black surfaces, bone-white text and a single ember
orange for action. No purple gradients, no glass confetti, no eleven competing badges.
The timeline is a working surface, not a poster. The score is a number, not a trophy.
When a clip is verified, the interface says *verified* and stops talking.

**A desk, not a feed.** The Connect screen is a short list of providers you actually
control. The Editor is one source, one transcript, one set of windows. The Clip screen
is the cut, the hook, the caption, the post. Everything else is one level down.

**Honest by construction.** Every clip has a measured trace and, when a judge was
available, an independent verdict. A cut with a dead payoff is not promoted because the
number is high. Three strong clips beat three clips. One honest clip beats a padded
podium.

## The desktop app (Electron)

`v5.7.3` is the current **standalone desktop** release:

| OS | Download | Under the hood |
|---|---|---|
| Windows x64 | `ClipBlitzStudio-5.7.3-setup.exe` | Electron + bundled Python backend |
| Windows portable | `ClipBlitzStudio-5.7.3-windows.zip` | unzip and run `ClipBlitzStudio.exe` |
| Windows APK | `ClipBlitzStudio.apk` | the phone companion shell |

The macOS and Linux builds are produced by `electron.yml` but are not attached to the
v5.7.3 release yet; earlier cross-platform builds are still on
[Releases](https://github.com/agra-aarav15/clipblitz-ai-shorts/releases).

One double-click. No terminal, no browser tab, no Python install, no `pip`, no
`npm`, no WebView2 prerequisite. The app starts its own backend on a loopback port,
waits for health, and opens a native Chromium window. The backend, ffmpeg, ffprobe,
yt-dlp and the web studio are inside the package. Your clips, jobs, providers and
YouTube token live in the OS user-data folder, not inside the app.

Unsigned builds are honest about the operating system: Windows SmartScreen may ask
once; macOS Gatekeeper requires *Open Anyway* until the app is signed and notarized
with an Apple Developer ID; Linux AppImage needs `chmod +x` (the `.deb` does not).
Code signing is a certificate problem, not a code problem, and the build is wired for
the standard electron-builder signing variables.

## Unsafe, and the temporary alternative

These are not features we hide in a corner. They are lines we do not cross, because
they break the product or the people using it.

| Unsafe / unsupported | Why it is a bad trade | Temporary alternative |
|---|---|---|
| **Proxying consumer Gemini web chat as an API**, scraping browser cookies, or wrapping the chat UI | It is not an API. It breaks on every auth change, burns the account, violates Google's terms, and cannot be made reliable by disguising it. | Use the **official Gemini API** or **Vertex AI** on the Google Cloud project you own. A free API key is the temporary path; the same provider popup accepts it. |
| **One shared Google OAuth refresh token** for every install | Every user would act as the same account; quotas, consent and revocation become impossible to reason about. | Each user connects their own Google account. A verified **Desktop app** OAuth client + the YouTube Data API is the supported path; use test users until verification. |
| **Downloading or reposting content you do not own**, removing watermarks, bypassing DRM | It is a legal and platform problem, not a growth hack. | Use the rights gate, your own footage, licensed sources, or explicit permission. The clip receipt records what the app knew. |
| **Driving a logged-in browser to evade rate limits, CAPTCHAs or bans** | It is fragile, hostile to the platform and to the person whose session is being used. | Add a provider key, use a local model, lower concurrency, or wait for the quota. The app surfaces 429s honestly instead of hiding them. |
| **Pretending a rejected clip is verified** | It destroys the only thing the product has: trust in the score. | The app returns fewer clips, or an empty podium with the reason. Add a judge, or make a manual cut from the transcript. |

If you need a stopgap while you wait for a key or verification: run the **measured**
path, label the result unverified, and do not publish it as a verified highlight. The
app already does that. Do not build a fake API around a consumer chat.

## What's new in v5.7.3

Live clips got a facecam layout, captions with attribution, and multi-stream quota. Audio is
now synced to video, captions are repaired, and quality and upload-limit reporting is clearer.
YouTube OAuth is reliable again: the result page is HTML, the auth request carries
channel-read scope, `unauthorized_client` asks for re-consent, the UI shows the redirect URI,
and an upload-only token counts as ready. Full notes: [docs/RELEASE-NOTES-v5.7.3.md](docs/RELEASE-NOTES-v5.7.3.md).

## What's new in v5.7.0 — the Live Chat Radar

A live stream is a different editing problem: the moment is happening now, and the
audience tells you where it is. **Live** watches a YouTube or Twitch live chat without
an API key, remembers every burst, and cuts the reaction window — immediately for a
launch stream, or while the chat is quiet when CPU matters.

- **Paste a live URL, walk away.** YouTube is read through the public web
  continuation; Twitch is read through the anonymous IRC chat. The watcher keeps a
  rolling chat log on disk and scores 5-second message buckets against the stream's
  **own median**. A quiet chat and a screaming chat are both judged against themselves,
  so the radar does not need a global "messages per second" number.
- **It remembers the window, not just the timestamp.** Each spike becomes
  `burst_start - 25 s` → `burst_end + 15 s` (configurable), so the clip includes the
  thing people reacted to before they started typing. Windows are de-duplicated and
  capped (default 6).
- **Shutdown-safe.** State lives in `data/live/<video-id>/`: `session.json`, the chat
  log, downloaded sections and captions. A closed app does not lose the session; the
  next launch resumes it. A stream that ended while the app was off is read from the
  live-chat replay when YouTube still exposes it.
- **Post first, or wait for quiet chat.** Choose **Post first** for a launch stream:
  the spike window is cut from the live DVR as soon as it ends. Choose **quiet chat**
  to render at most one saved spike per 45 s, and only when the last 20 s of chat is
  below 35% of that spike's own rate. **Render now** is the explicit override.
- **Clips are the same 1080×1920 output as Studio**, with source captions when
  available, focus framing, grade, vignette and a thumbnail. Only the spike section is
  downloaded (`yt-dlp --download-sections`); the whole VOD is never pulled. Twitch is
  read from its live DVR window, so no multi-gigabyte recording is left on disk.
- **Auto-post is real, and gated.** Tick *I own this stream, or I have permission* and
  connect YouTube with the app's own OAuth client; finished clips upload through the
  official YouTube Data API with a title, description and hashtags generated from the
  stream title and the chat reaction. Until rights are cleared, the clip says
  `waiting_for_rights` and nothing leaves the machine. If OAuth is missing it says
  `not_connected`; there is no shared token in the binary.
- **No AI provider is required for the radar.** Spike detection is arithmetic. Titles
  are a cleaned reaction plus a short stream-title prefix, not a claim that a language
  model understood the scene. Provider keys only affect the rest of Studio.

**Real proof on a finished broadcast.** The 60-minute *United Airlines Widespread
System Outage* YouTube live stream (`ArAxjdWSvk8`) produced **4,497 persisted chat
messages**, **2 remembered spikes**, and a **45.0 s clip at 1080×1920 with audio** from
the `70.0–115.0 s` window (26 messages from 26 people). On Twitch, an anonymous
connection persisted **377 messages** from a busy channel and a **36.6 s DVR section**
was downloaded while the stream was live. The YouTube clip and caption survive a
server restart. No upload was made.

**What is honest about the live path.** YouTube's live-chat continuation is a public
web endpoint, not a documented API, and Twitch IRC is an unofficial read path: either
can change without notice, and a stream owner can disable chat. DVR length is
controlled by the platform, so a very old spike may no longer be downloadable — the
session records that error instead of pretending. Twitch has **no chat replay** for a
stream the app missed and its live DVR disappears when the broadcast ends; that is why
**Post first** is the Twitch default, and why an app that is off for the whole Twitch
stream has nothing to score. YouTube's replay is used when YouTube still exposes it.
Auto-post only covers **YouTube**; TikTok, Instagram, Facebook and X remain assisted
one-click packages. The assistant cannot create a YouTube channel or complete Google
consent for you.

### Also in this release

- **Electron on Windows, macOS and Linux.** The same native shell on every OS, with
  the backend, ffmpeg, ffprobe and yt-dlp bundled per CPU. No terminal and no external
  browser for the studio. See `studio/electron/README.md`.
- **Per-platform packaging in GitHub Actions.** NSIS on Windows, DMG + ZIP on macOS
  (x64 and arm64), AppImage + deb on Linux. Unsigned until certificates are supplied.
- **Cold first launch is not a crash (5.6.3).** The bundled engine is a PyInstaller
  binary; antivirus and self-extraction can take about a minute on the first run. The
  shell waits up to four minutes on the splash instead of declaring failure at 60 s.
- **Real three-video proof, not a synthetic clip.** TechWiser's *The AI Bubble Has
  Burst!!!* (13:39) → **1 verified 19.98 s cut** (score 74); F1's *Why NO F1 Driver Can
  Drive Like Max Verstappen* (9:20) → **1 verified 43.87 s cut** (score 87); MrBeast's
  *$250,000 Hunger Games In Real Life* (33:57) → **1 verified 56.67 s cut** (score 76).
  Every file is 1080×1920 with audio. Results, timings and the 429 trail live in
  `studio/VERIFICATION-v5.6.1.md`.
- **Caption language had a real bug; 5.6.1 fixes it.** YouTube serves translated tracks,
  and the old picker chose the one with the most words. MrBeast's English video was read
  through an Urdu translation and the judge returned an empty podium. The picker now
  reads the source language from the download sidecar, prefers the original English
  track, and only then the richest track.
- **Fallback titles are cleaned (5.6.2).** When every provider is rate-limited, the
  transcript line used as a title loses `>>`, `[music]`, repeated words and dangling
  half-sentences instead of being published raw.
- **Settings survive on read-only app bundles.** Provider/YouTube keys write to the
  user-data folder; the macOS `.app` never needs to be writable.
- **OAuth redirect follows the real port.** If 4300 is busy, the app uses the next
  port and the Google redirect tells the truth instead of pointing at a dead URL.

## What's new in v5.5.1

- **A real-URL bug fixed.** On a YouTube link, one caption language returned HTTP 429
  *after* the video downloaded; yt-dlp's non-zero exit killed the job at 1%. Captions
  are optional now (`--ignore-errors`), and a downloaded video is kept even when the
  caption request fails. A real 275 s YouTube link then ran captions → ARGON →
  render in **71 s with zero provider keys** (one 15.9 s 1080×1920 clip, measured-only).
- The native window was launched from the published bundle: title present, WebView2
  child running, `/api/health` 200. Details: `studio/VERIFICATION-v5.5.1.md`.

## What's new in v5.5.0

- **One provider popup.** Connect is no longer a grid of vendor-specific keys. Press
  **Add provider**, paste a base URL, key (optional), exact model id, and optionally
  context/tokens/temperature/headers; **Find models** and **Test connection** are in
  the same popup. Providers live in `data/providers.json`, keys are masked, and an
  empty list means measured-only clips (no silent fallback).
- **YouTube captions first.** `yt-dlp` now downloads the source's timed captions
  (`json3` word offsets, VTT/SRT fallback). A YouTube link is transcribed without any
  speech-to-text key; local uploads and caption-less videos still use STT.
- **A real desktop window.** `ClipBlitzStudio.exe` is a native WebView2 window — no
  console, no browser tab. The same bundle also ships `ClipBlitzStudio-server.exe`
  for MCP and command-line use. If WebView2 is missing, the app says so and opens the
  browser.
- **Installer rebuilt in GitHub Actions.** Per-user, no admin prompt, Start Menu and
  optional desktop shortcut, uninstaller, bundled CPython/ffmpeg/yt-dlp/web/plugin,
  and it launches the window.
- **Not done, on purpose:** no Gemini consumer-chat proxy (not an API, against
  Google's terms) and no public one-click YouTube upload without a verified OAuth
  client and quota. See `studio/VERIFICATION-v5.5.0.md`.

## What's new in v5.4.4

Correctness and speed, not features. Full evidence: `studio/VERIFICATION-v5.4.4.md`.

- **A repaired clip is scored on the repaired window.** Re-measuring used to leave the
  old window's saved factors in place, so the score described a cut that no longer existed.
- **No rejected podium.** A gate-failed cut is no longer returned as the result when a
  judge spoke. A measured-only run (no key) still returns its best window, labelled
  unverified.
- **An incomplete judge call is not a pass.** Rows returned without a judgement are marked
  `unjudged`, fail the gate and are recorded as offline.
- **`hook_speed` measures the real delay** to the first hook in the first ten seconds
  instead of collapsing to 0/1.
- **Repair reaches the defects it can fix.** Weak hooks, slow opens, too-long windows and
  truncated lists enter the repair pool; a premature ending extends to the next sentence
  end; an over-long window keeps its setup. Repairs run without a key too.
- **No intro openers.** Machine-built windows cannot open on a greeting or sponsor read.
- **Long videos rank in seconds.** Window lookups bisect a cached index; a synthetic
  90-minute offline run fell from "did not finish in 300s" to 11.5s (10-minute: 31.3s to
  3.2s) on this machine.
- **A real Windows installer.** `ClipBlitzStudio-5.4.4-setup.exe`: per-user install, no
  admin prompt, Start Menu/desktop shortcuts, uninstaller, bundled ffmpeg/yt-dlp/web/plugin,
  and the studio opens in the browser. Built and install-tested in GitHub Actions.
- **Real media found real defects.** A TV episode is pillarboxed; the focus crop could
  include the black bar, and the active picture area is now measured and clamped. AV1
  scene detection decoded every frame for 15+ minutes; it now reads keyframe marks in
  1.8s. Clips can no longer end on "subscribe" or "The End" cards. A slow local model is
  capped instead of stalling a job. A suspense scene is no longer labelled "hype" because
  of the word "yes". Evidence: `studio/VERIFICATION-REAL-MEDIA-v5.4.4.md`.
- Every offline suite passes: 772 checks in the studio checkout, 788 in the repository
  checkout (17 extra manifest checks there; the frozen-tree comparison skips because that
  tree is not adjacent in the repository layout).

## What's new in v5.4.3

- **One engine.** ProX v5, B2 Pro X, APEX and Both are retired from the UI, health payload
  and agent tools. Old jobs still load; every new job is ARGON.
- **Many providers.** Groq, Gemini, Cerebras, OpenRouter, Together, OpenAI, a no-key
  Pollinations fallback, and any local OpenAI-compatible server (Ollama). Multiple keys,
  ordered failover, cooldowns, 120s timeout. A 68-minute episode fell from 48.8 to 26.4
  minutes with transcript caching and parallel editor chunks.
- **Better coverage.** The judge pool guarantees one candidate per time slice; the podium
  no longer fills a third slot with a usable-but-flawed clip.

## What's new in v5.1.0

- **ARGON now scores both edges of a clip.** It measures the ending from the last word,
  the next word and the real pause between them; a cut through a word scores 0.15, a
  continuous next word does not count as a pause, and a finished sentence with room
  scores 0.78-1.0. It also labels a dangling opening ("But the main reason..."), a
  two-word fragment and a mid-sentence start, and repairs a weak opening to the previous
  or next complete sentence.
- **Self-summary lines** ("the point is", "the result was", "what I learned") are mined
  as payoff anchors, not only laughter and measured peaks.
- **Competitor study**: SupoClip's AGPL code was not copied; its boundary/opening ideas
  were independently implemented. AutoShorts is a generator, not a clip selector. The two
  Haris repositories are release-only, so only their README feature gaps were recorded.
  Details: `studio/docs/COMPETITOR-NOTES.md`.

## What's new in v5.0.2

- **Tail fallback edge case.** If commentary was continuous and the next word was longer
  than the 1.2s search window, the short fallback tail could land 0.1s inside that word.
  The tail now clamps to the next word's start. Covered by a regression test (71 ARGON
  checks). This is the only change from 5.0.1.

## What's new in v5.0.1

- **Endings breathe.** ARGON now walks to the first real pause after the last word and keeps
  0.8s of room (1.15s after a measured laugh) instead of trimming to 0.3s. It finishes a word
  that crossed the old cut, never chops the next syllable, and shortens the closing fade to
  0.12s. Measured on the F1 cuts: 0.53-0.80s tails instead of 0.29-0.36s. `CB_TAIL_PAD`
  changes the target.
- The Windows bundle uses the full BtbN ffmpeg with `libdav1d`, and YouTube ingest prefers
  H.264 at 1080p, so AV1 sources no longer stall the scene pass.

## What was new in v5.0.0

- **ARGON, one unified engine.** A four-channel anchor graph (spoken hooks, story arcs,
  measured peaks, cinematic beats), multi-scale sentence-aligned windows, 16 measured
  features, an exact-transcript retention judge, a non-compensatory ending/context gate, a
  deterministic repair loop, and MMR diversity. It became the only product engine in 5.4.3;
  ProX v5, B2 Pro X, APEX and Both are retired.
- **A judge that names the defect.** The LLM returns hook, payoff, emotion, shareability,
  rewatch, clarity, retention-at-3s, retention-to-end and concrete flags. It never invents a
  timestamp; it rates the exact final window.
- **The same honest box.** Rights gate, measured claim-risk report, licence record, edit
  receipt, clearance certificate, local learning loop, metadata-only Scout, ClipBench and the
  agent/MCP surface are unchanged. Nothing publishes without a human.

---

## ARGON, the unified engine (ClipBlitz Studio v5.7.0)

ARGON chooses the cut from spoken hooks, story arcs, self-summary lines, measured peaks and
cinematic beats. It is the only engine exposed in the UI, health payload and agent tools.
ProX v5, B2 Pro X, APEX and Both are retired; their source remains only as frozen reference
code so old jobs still load.

## Providers

ARGON runs offline without any key. When an editor/judge is available, the app uses an
ordered pool and fails over: Groq, Gemini, Cerebras, OpenRouter, Together, OpenAI, a no-key
**Pollinations** fallback, and any local OpenAI-compatible server (**Ollama/LM Studio** —
the permanent/free option). Multiple keys per provider, `CB_AI_ORDER`, 120s timeout and
provider cooldowns. Keys stay in `.env`; they are never sent to health, UI or logs. See
`studio/.env.example`.

## Works on any fresh PC — and on your phone

<p align="center">
  <img src="docs/shots/05-mobile-studio.png" width="280" alt="ClipBlitz Studio on mobile" />
  &nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;
  <img src="docs/shots/04-connect.png" width="560" alt="Connect screen with phone address and hardware capability" />
</p>

- **One-click fresh-PC install:** `START.bat` checks for Python and installs it silently if missing. Bundled `ffmpeg` and `yt-dlp` ship inside the release zip — nothing else is downloaded.
- **Use it from your phone:** Open the printed `http://192.168.x.x:4300` address in your mobile browser. The computer does all the heavy video rendering; your phone controls the studio and previews the clips. Add to Home Screen for a native app feel.
- **Hardware-aware protection:** The host machine is measured (CPU cores, RAM, ffmpeg). Weak devices are told immediately: *"This device can't render clips. Use your laptop or PC to render them."* — avoiding mid-render crashes.

---

## Rights Guardrails — post what you have the right to post

ClipBlitz makes the safe path the easy path and makes a risky post loud. It never touches
content matching: there is no pitch shift, speed change, mirror or fingerprint trick anywhere in
the code, because those are circumvention — Content ID finds unlicensed re-uploads anyway, and
trying to dodge it is what gets channels terminated.

- **One-time rights gate.** Before the first automatic upload from a job, the Clips screen asks
  whether the material is your own, licensed, or a transformative fair-use edit, with an honest
  note on each. The answer is stored on the job and shown on it. Auto-post waits for it; the clip
  file is never withheld, so posting by hand stays the owner's call.
- **Source awareness.** A job started from a YouTube link records the uploader channel and video
  id (from the yt-dlp metadata the download already fetched) and shows them on every clip card,
  flagging the clip when that is not the channel you connected for posting.
- **Transformative-edit badge.** Rendered clips list the layers the render actually applied —
  captions burned into the picture, vertical reframing, the film grade, the J-cut — as one line,
  so a fair-use claim is anchored to something real and verifiable.
- **Claim-risk report.** What can honestly be measured before a clip goes anywhere: sustained
  non-speech audio outside the transcript (the shape of a music bed, theme or intro sting, with
  its timestamps), a source downloaded from a channel you may not own, an unrecorded or expired
  licence, and any clip carrying fewer transformative layers than the rest of the set.
- **Licence record and edit receipt.** `POST /api/job/<id>/licence` stores who granted what, with
  a reference and an expiry; `GET /api/job/<id>/receipt` writes the manifest — exact window of
  every cut, the engine that rendered it, the work that render applied, and sha256 hashes of the
  source and each output file. A claim is argued with paperwork, not with memory.

<p align="center">
  <img src="docs/shots/02-clips.png" width="900" alt="The Clips screen with the copyright-safety panel open" />
</p>

Clipping **your own** long videos is always safe and is the primary use case. Other people's
material needs a licence or genuine fair use — and no tool can make somebody else's work
uncopyrighted, because a content-matching system matches the work itself. Full text:
**Copyright and strikes** in [studio/SETUP.md](studio/SETUP.md).

## A learning loop that stays on your machine

Every choice on a finished clip — posted, re-rendered from the Candidate Lab, hand-cut on the
Transcript timeline — is logged to a local `data/learning.json`, together with that clip's
measured factor breakdown and the candidate pool it was chosen from. Three layers learn from
those choices, each with its own evidence bar:

| Layer | Needs | Moves |
|---|---|---|
| Global taste | 10 choices | payoff / hook / pacing / story, up to **10% per factor** |
| Per engine | 15 choices **on ARGON** | ARGON only, up to 5% more, so the local model follows what you keep |
| Factor over-index | 8 choices that carried a candidate pool | the measured factor your kept cuts beat their own pool on, up to 6% |

Recent choices count more than old ones (half as much after 45 days), so the engine follows your
taste instead of being haunted by your first week. Below a threshold nothing moves, so a fresh
install ranks exactly like the shipped engine, and a `both`-engines run always scores on the
shared profile because one analysis pass has exactly one ranking. The Connect screen shows the
real counts, shares, medians and the plain-language *why* behind every multiplier in effect, with
a Reset button. No cloud, no external service, no extra scope on
the YouTube OAuth consent (`youtube.upload` cannot read Analytics, so view/retention feedback is
intentionally not pulled rather than silently widening what the app is allowed to do).

---

## Use it from an AI agent

The engine is not tied to the window. `studio/plugin/` is a plugin for an agent runtime —
Claude Code through its `--plugin-dir` flag, or any MCP client — and it exposes the same cuts
the app makes.

```
python -m clipblitz.agent cut episode.mp4 --clips 4 --json   # one shot, prints the clips as JSON
python -m clipblitz.agent risk <job_id>                      # what to check before publishing
python -m clipblitz.agent receipt <job_id>                   # write and show the edit receipt
python -m clipblitz.agent mcp                                # the MCP server itself, on stdio
```

Tools: `cut_clips`, `job_status`, `job_clips`, `risk_report`, `edit_receipt`, `learning_state`.
If a Studio is listening on `127.0.0.1:4300` the job goes through its own HTTP API — one writer
for `data/jobs.json`; if nothing is listening, the identical pipeline runs in-process. Either way
the agent feeds the same local learning store you train by hand. There is no publish tool: editing
is the plugin's job, and publishing stays a human decision made in front of the rights gate.

The ready-to-run Windows release carries `studio/plugin/` next to the EXE, and the EXE is the
same entry point, so the agent path needs no Python installed either: `ClipBlitzStudio.exe --mcp`
serves the identical MCP server on stdio, and `ClipBlitzStudio.exe --tools` prints the schemas.

---

## Quickstart

### Option A: Windows desktop app (recommended)
1. Download **`ClipBlitzStudio-5.7.3-setup.exe`** from [Releases](https://github.com/agra-aarav15/clipblitz-ai-shorts/releases/tag/v5.7.3).
2. Run it. It installs for the current user, bundles the engine, ffmpeg, ffprobe,
   yt-dlp, the web studio and the agent plugin, and creates Start Menu + optional
   desktop shortcuts.
3. It opens the **ClipBlitz Studio** window when the install finishes. No terminal,
   no browser tab, no Python install.
4. Uninstall from Windows Settings → Apps at any time. Your clips and jobs stay in
   `%APPDATA%\ClipBlitz Studio`.

Prefer a portable folder? Download **`ClipBlitzStudio-5.7.3-windows.zip`**, unzip it,
and run `ClipBlitzStudio.exe`. `ClipBlitzStudio.apk`, the phone companion shell, is on the
same release.

### Option B: Clone from source
```bash
git clone https://github.com/agra-aarav15/clipblitz-ai-shorts.git
cd clipblitz-ai-shorts/studio

# Fetch the bundled ffmpeg + yt-dlp (one time)
powershell -ExecutionPolicy Bypass -File scripts\fetch-tools.ps1   # Windows
bash scripts/fetch-tools.sh                                        # macOS / Linux

# Run the studio
python run.py                                                      # -> http://localhost:4300
```

Paste your free Groq key ([console.groq.com/keys](https://console.groq.com/keys)) into the **API keys** card, drop a video or paste a YouTube URL, and press **Edit my video**. No keys? Press **Demo video** for a generated end-to-end test run.

---

## Project Layout

```
studio/                 # Flagship ClipBlitz Studio (port 4300) — both engines, phone-ready
  run.py                # Studio server entry point
  START.bat             # One-click Windows launcher (silent Python install)
  start.sh              # macOS / Linux / Termux launcher
  clipblitz/            # Unified engine (pipeline, virality, cinema, rights, agent, server)
  web/                  # Obsidian Keynote UI (monochrome glass, PWA manifest, self-hosted fonts)
  plugin/               # Agent plugin: MCP server, /cut command, skill
  android/              # Android WebView companion app source
  SETUP.md              # Complete guide for fresh PCs, phones, and Termux
docs/shots/             # Unaltered, real screenshots of every screen
BEGINNER-GUIDE.md       # Zero-terminal guide for non-developers
SETUP-YOUTUBE.md        # YouTube Data API v3 OAuth walkthrough
```

---

## Technology

- **Backend:** Pure Python 3 standard library `ThreadingHTTPServer`. Zero pip packages required to run from source.
- **Frontend:** Pure HTML5, CSS3, vanilla JavaScript. Zero build steps, zero npm, zero external CDNs.
- **Typography:** Self-hosted `Inter`, `JetBrains Mono`, and `Space Grotesk` woff2 fonts.
- **Video:** Bundled `ffmpeg 9.0.1` and `yt-dlp`. Blur-pad 9:16 framing, ASS word-pop subtitle animations.
- **AI Dual-Brain:** Groq (`openai/gpt-oss-120b` or `llama-3.3-70b`) as primary brain + Google Gemini (`gemini-2.0-flash`) as automatic failover.

---

## License

MIT License. Free to use, modify, and self-host for personal and commercial projects.
