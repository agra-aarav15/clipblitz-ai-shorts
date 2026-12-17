<p align="center">
  <img src="assets/logo.png" width="112" alt="ClipBlitz Studio" />
</p>

# ClipBlitz Studio

**One engine: ARGON.** Drop one long video; it finds the moments, measures both edges,
judges the exact transcript, and renders vertical cuts with captions. The old ProX v5,
B2 Pro X, APEX and Both modes are retired from the product; old jobs still load, but no
new job can select them.

Runs on any fresh PC and on your phone over Wi-Fi. Pure Python standard library,
self-hosted fonts, no build step, no CDN, no tracking.

- **ARGON** builds one candidate graph from spoken hooks, story arcs, self-summary lines,
  measured peaks and cinematic beats, plus an LLM editor pass that proposes exact windows.
  It explores multiple sentence-aligned lengths, judges the exact final transcript, rejects
  a great hook with a dead ending, repairs named defects deterministically, and selects a
  diverse podium with MMR. The opening and ending are measured, not assumed: a cut through
  a word scores 0.15, continuous speech is not a pause, and a finished sentence keeps real
  room after it. It also trims edge silence, detects burned-in source captions and moves
  the new captions above them, can follow faces with an optional auto crop, adds a subtle
  slow zoom, and gives every rendered clip a poster thumbnail.
- **Retired:** ProX v5, B2 Pro X, APEX and Both. Their source remains only so old jobs can
  be read; they are not exposed in the UI, health payload or agent tools.

![Studio with the engine selector](docs/shots/01-studio.png)

## Run it

Windows: double-click **`START.bat`** (installs Python silently if the machine has none).
macOS / Linux / Termux: `bash start.sh`. Full guide: **[SETUP.md](SETUP.md)**.

```
ClipBlitz Studio v5.7.0 (engine: ARGON) → http://localhost:4300
  your phone (same Wi-Fi)  http://192.168.31.103:4300
```

The startup lines above are the whole install: ffmpeg and yt-dlp ship in `bin\`, the UI and
fonts are served locally, and your API keys live only in this machine's `.env`.

### The standalone app (Electron)

The current release also ships a **single-window desktop app** for Windows, macOS and
Linux. It contains the engine, ffmpeg, ffprobe, yt-dlp and the studio; it opens its own
window, not a terminal and not a browser tab. Download from
[Releases](https://github.com/agra-aarav15/clipblitz-ai-shorts/releases/tag/v5.7.0):

| OS | File |
|---|---|
| Windows x64 | `ClipBlitzStudio-5.7.0-win-x64-setup.exe` (or the portable `-win-x64.zip`) |
| macOS arm64 / x64 | `ClipBlitzStudio-5.7.0-mac-arm64.dmg`, `ClipBlitzStudio-5.7.0-mac-x64.dmg` |
| Linux x64 | `ClipBlitzStudio-5.7.0-linux-x86_64.AppImage`, `ClipBlitzStudio-5.7.0-linux-amd64.deb` |

Data lives in the OS app-data folder (`%APPDATA%\ClipBlitz Studio`,
`~/Library/Application Support/ClipBlitz Studio`, `~/.config/ClipBlitz Studio`). The
builds are unsigned: Windows SmartScreen may warn once, macOS needs right-click → Open,
and Linux AppImages need `chmod +x`. See **`electron/README.md`** for the build, the
signing variables, and the self-test. The three-video evidence is in
**`VERIFICATION-v5.6.1.md`**.


## Live Chat Radar

The **Live** tab watches a YouTube or Twitch live stream's chat without an API key.
YouTube uses its public web continuation; Twitch uses anonymous IRC. It scores
5-second buckets against the stream's own median, remembers each burst as a window
that starts **25 s before** and ends **15 s after** the burst, and stores everything in
`data/live/<video-id>/` so a closed app resumes on the next launch. **Post first** cuts
from the live DVR immediately; **quiet chat** renders at most one saved spike per 45 s
and only while the last 20 s of chat is quiet relative to that spike. **Render now** is
the explicit override. Twitch has no useful chat replay and its DVR ends with the
broadcast, so Post first is its default; YouTube replay is used when available.

Rendered clips use the same 1080×1920 path as Studio, with captions when the source
has them. Auto-post is available through the official YouTube Data API after the
**Connect** screen completes OAuth; it stays disabled until you tick the rights box.
TikTok, Instagram, Facebook and X remain assisted one-click packages. See the root
[README](../README.md#whats-new-in-v570--the-live-chat-radar) for the real 4,497-message
proof and the honest limits (public chat endpoint, DVR retention, replay availability,
no channel creation).

## Channel kit

`CHANNEL-SETUP.md` has the account/OAuth steps; `docs/archive/CHANNEL-LAUNCH-PLAN.md` has the launch-week calendar generated from the reels and the MIT `youtube-agent-skill` tools. Prepared avatar and banner live in `docs/channel/`.

## Providers

ARGON does not require a provider: the deterministic pass runs offline. When an editor or
QC judge is available, the app uses an ordered pool and fails over automatically:

- **Free/keyed:** Groq, Gemini, Cerebras, OpenRouter free models, Together, OpenAI.
- **Permanent/free/local:** any OpenAI-compatible server, including Ollama
  (`ollama pull qwen2.5:3b`, then `ollama serve`). Set `CB_LOCAL_BASE` and
  `CB_LOCAL_MODEL`; nothing leaves the machine.
- **Free/no key:** Pollinations (`text.pollinations.ai`) is the last shared fallback
  when no local server is running.
- Multiple keys per provider can be comma-separated (`CB_GROQ_KEYS`, `CB_GEMINI_KEYS`).
  `CB_AI_ORDER` sets the order. A rate-limited provider goes on cooldown instead of making
  every parallel call wait on the same exhausted key.

Keys stay in the local `.env`; they are never sent to the UI, health payload or logs. See
`.env.example` for every variable.

## What is honest here

- Every score comes from the QC judge reading the exact final cut plus measured audio
  (laughter, energy, pacing). Factor breakdowns are on every card.
- The hardware readout is measured, not invented: cores, memory and an ffmpeg check run on the
  host. A device that cannot render says so **before** any job starts — "This device can't
  render clips. Use your laptop or PC to render them." — instead of crashing mid-render.
- A phone used as the controller renders nothing; the studio host does. That is why the phone
  experience has no hardware tension. Running the engine *on* an Android phone is supported
  via Termux (`bash start.sh`) and the same hardware check applies there.

## Rights, on purpose

Before the first automatic upload from a job, the Clips screen asks the one question that
actually matters: is this your own content, licensed, or a transformative fair-use edit? Your
answer is stored on the job and the post waits for it. The clip file is never withheld, so
posting by hand stays the owner's call. A job started from a YouTube link also shows the
uploader channel and video id on every clip card and flags it when that is not the channel you
connected.

There is deliberately no evasion here: no pitch shift, speed change, mirror or fingerprint
trick. Content ID finds unlicensed re-uploads anyway, and hiding from it is what gets channels
terminated. See the **Copyright and strikes** section in [SETUP.md](SETUP.md).

## Copyright safety, measured

`GET /api/job/<id>/audit` recomputes every displayed score from its recorded trace and
returns `reproducible: true/false` for each clip.

`GET /api/job/<id>/risk` returns what can honestly be measured about a job before it goes
anywhere: sustained non-speech audio outside your transcript (the shape of a music bed, theme
or intro sting, with its timestamps), a source downloaded from somewhere you may not own (with
the uploader yt-dlp reported), a missing or expired licence, an unanswered rights gate, and any
clip that carries fewer transformative layers than the rest of the set. Every flag is a
measurement taken from data the pipeline already produced, and none of it is a legal verdict.

`POST /api/job/<id>/licence` stores the licence record next to your rights answer — who granted
it, a reference, an expiry date — because a claim is argued with paperwork, not memory.

`GET /api/job/<id>/receipt` writes the edit receipt: the exact window of every cut, the engine
that rendered it, the transformative work that render actually applied (burned-in captions, the
reframe, the grade), and sha256 hashes of the source and each output file.

`GET /api/job/<id>/certificate` bundles all of it — the risk report, the licence record, the
edit receipt and the sha256 of the source and every render — into one artifact with its own
digest, written to `data/certificates/`. Anyone can re-check it against the files without
trusting this studio:

```
python scripts/verify_certificate.py data/certificates/<job>.json --root data
```

The **clearance gate** is the other half of the same idea. Advisory is the shipped default and
keeps exactly the behaviour above: the report measures, publishing asks first, a render is
never held. With `CB_RIGHTS=strict` imported media stops even earlier — nothing renders and
nothing publishes until you answer the rights question or record an **override with a written
reason**, which is stored on the job and quoted in the certificate. No clearance ever happens
automatically, and the demo video the studio generates itself is exempt. Every import is also
recorded in `data/sources.json` (where it came from, its size, a quick identity, the jobs it
fed), and the Clips screen shows the gate's mode, its current state and the certificate button
next to the rights panel; `GET /api/gate` exposes the same read to anything else.

What none of it does is make somebody else's video uncopyrighted. A content-matching system
matches the work itself, so no crop, caption or re-encode removes the match, and this studio
will not ship a button that pretends otherwise.

![The Clips screen with the copyright-safety panel: level, measured flags, licence record and edit receipt](docs/shots/02-clips.png)

## What I've learned (local, honest)

Every clip you post, re-render from the Candidate Lab or hand-cut on the Transcript screen is
one logged choice. Three layers learn from those choices, each with its own evidence bar:

| Layer | Needs | Moves |
|---|---|---|
| Global taste | 10 choices | payoff/hook/pacing/story, up to 10% per factor |
| Per engine | 15 choices **on ARGON** | ARGON only, up to 5% more, so the local model follows what you keep |
| Factor over-index | 8 choices that carried a candidate pool | the measured factor your kept cuts beat their own pool on, up to 6% |

Older choices count for less (half as much after 45 days), so the engine follows your taste
instead of being haunted by your first week. Below a threshold nothing moves, so a fresh install
ranks exactly like the shipped engine. There is one analysis pass and one ranking. The Connect screen shows the real
counts, shares, medians and the plain-language *why* behind every multiplier in effect, with a
Reset button. The store is a local `data/learning.json`; nothing is uploaded and there is no
cloud training.

Say **what** was wrong, not just which one you preferred. Every head-to-head call takes an
optional note in your own words — "ends mid-sentence", "the laugh is cut off" — stored with
that choice and quoted back to the QC judge on the next run as a standing complaint it must
flag. A note is capped at 280 characters, deduplicated newest-first, and never invented: with
no notes written the judge prompt is byte-for-byte the one that shipped. `GET /api/learning`
carries them under `notes`.

A fourth layer sits on top of those three: the trained model (`clipblitz/trainer.py`). It is a
local pairwise ranker over the same measured factors, pre-trained on this install's own judge
verdicts and post-trained on your real choices. It only activates when the newest fifth of your
choices says it ranks the kept cut above the candidates it beat, at 0.55 or better, and it
moves ranking weights by at most 6% per factor inside the same 10% cap. Every fit is one line
in `data/model_log.json`; a fit that cannot prove itself leaves the previous model exactly as
it was. Re-train on demand from the card, `run.py --train`, `POST /api/train` or the
`train_model` agent tool. With `CB_LAB=0` the whole layer is off and the studio behaves exactly
like v4.1.0.

![Connect screen with the phone and machine cards](docs/shots/04-connect.png)

## Scout the next video (metadata only)

The **Scout** screen answers "what should I cut next?" without touching a single byte of
media. Type a niche and the bundled yt-dlp answers with metadata only — titles, channels,
view counts, publish dates, durations. Every result is measured into six features: velocity
(views/day, log scale), reach, freshness (30-day half-life), duration fit around the
~20-minute sweet spot, curiosity signals actually present in the title, and channel fit from
your own `data/jobs.json`. Nothing is imputed: a field the source did not report stays
unmeasured, is shown as unmeasured, and is excluded from the score.

Judging a proposal is one click — **Make** or **Pass**. Each call is stored with the features
measured at judgment time, and pairwise evidence is mined from it (within one search, every
make against every pass), then fit with the same deterministic core as the taste model: the
newest fifth is held out, and a scout model activates only at 0.55+ make-beats-pass and
strictly above the incumbent, one line per attempt in `data/scout_model_log.json`. An active
model shifts a proposal's score by at most 8 points — it never touches a render.

**Make this** is the only place the scout causes a download: it records your make first and
then runs the normal import, so the whole rights layer applies exactly as it always does.
The **judgment queue** can still read pairs from older comparison jobs, but new jobs are
ARGON-only and do not create `both` pairs.

From a terminal or an agent: `python -m clipblitz.agent scout "podcast clips"`, or the
`scout_search` and `scout_queue` MCP tools — an agent can search and read the queue, but it
never judges for you. `CB_SCOUT=off` turns the scout off, `CB_LAB=0` removes all of it, and
`GET /api/scout` plus `POST /api/scout/search|judge|make` are the API underneath.

## The daily cycle (while you are away)

The **Today** card on the Scout screen is the one part of the studio that acts on a timer.
Once a day — from `CB_DAILY_HOUR` (default 09:00 local), up to `CB_DAILY_CUTS` times (default
1) — the server's own heartbeat searches your niches through the scout, cuts its own top-ranked
pick through the normal pipeline, harvests what finished, runs the ClipBench board and asks the
refit cadence. A machine that was switched off for a week does not skip the days it missed; it
simply works the next time it is on.

Its contract is narrow, and the test suite holds it to every clause:

- **It never judges.** No scout verdict is written and no choice is logged by the clock. The
  proposal it cuts keeps `verdict: null`, so the taste model never trains on its own opinion.
- **It never publishes.** `auto_post` is untouched; every post still needs you.
- **It cuts nothing on a machine that cannot render**, and nothing while the previous cut is
  still running — with the reason written down instead of a silent skip.
- **It rereads, it does not invent.** Today's pick is harvested out of the pipeline job that
  actually finished, and a cut that finished yesterday is never shown as today's.

```
CB_DAILY=on                  # off | on            (CB_LAB=0 removes it entirely)
CB_DAILY_HOUR=9              # local hour the day's cycle becomes due
CB_DAILY_CUTS=1              # 0-3 picks it may cut per day on its own
CB_DAILY_RESULTS=8           # results per niche search
CB_DAILY_TICK=600            # seconds between heartbeats
CB_DAILY_NICHES=podcast clips, gaming fails, cooking shorts, fitness motivation
```

`GET /api/daily` is the card's read, `POST /api/daily` runs a cycle now, `POST /api/daily/reset`
forgets the schedule (never your choices), and the server prints one line when a cycle runs. To
start it with the machine, run `scripts/install_autostart.bat` once — it drops a launcher in
your Startup folder (no admin, no service) and `scripts/uninstall_autostart.bat` removes it.

## ClipBench — the scoreboard

Every ranking claim in this studio gets scored on the same held-out pairs by
`clipblitz/clipbench.py`. It reads the stores, changes nothing and writes no model. Each
family faces the split its own model is gated on — the newest fifth of the pairs, chronological
— and every contender is scored on exactly those pairs:

| Family | Baseline | Fixed, never learns | Learned |
|---|---|---|---|
| Taste (judge verdicts + your choices) | `virality` — the mean of the measured factors | `one-shot` — one plausible weight set, chosen once | `taste-model`, when one is active |
| Scout (make/pass calls) | `measured` — the mean of the measured features | `one-shot` — reach and freshness, nothing else | `scout-model`, when one is active |

Accuracy is strict pairwise: the contender has to rank the kept cut above the one it beat. **A
tie is not a win** — so a constant scorer scores 0.00 and a coin flip is the 0.50 reference —
and every row carries its pair count and tie count next to the number. Below six held-out pairs
the row says `insufficient evidence` instead of printing something flattering, and with no
active model the board scores the baselines only and says so. The verdict line is allowed to
report that the learned model **lost**. Same data in, same board out.

Run it from the Scout screen, `GET /api/clipbench` (last board) or `POST` (run now), `python
run.py --bench`, `python -m clipblitz.agent clipbench`, or the `clipbench` MCP tool.
`CB_CLIPBENCH=off` switches the board off; `CB_LAB=0` removes it with the rest of the lab.

## ARGON, technically

One selection pass (`argon.rank`) and one render path. The engine:

- measures every candidate with the same factor set the local learning store understands;
- measures the opening (dangling conjunction, fragment, mid-sentence) and the ending
  (last word, next word, real pause), and repairs a weak opening;
- judges the exact cut, then applies a non-compensatory gate so a strong hook cannot save a
  dead ending or a clip that needs earlier context;
- measures the first pause after the old cut (up to 5.5s) and keeps 0.5-0.8s of room, or
  1.15s after a measured laugh, without cutting the next word;
- separates an acoustic reaction from laughter: a suspense sting is not a joke, and the
  ten-label emotion read (funny, suspense, shock, emotional, inspiring, angry, wholesome,
  hype, informative, awkward) is shown on every card; English, Hinglish, Hindi and Urdu
  cues are supported;
- selects a diverse podium with temporal/containment/lexical duplicate rejection and an
  emotion-diversity preference;
- reframes landscape sources with a full-height 9:16 focus crop that follows the largest
  face, instead of a blurred landscape plate. The crop path is smoothed and clamped, and
  the renderer writes a real 1080x1920 file;
- records a score trace on every clip: base blend, weights, factor contributions, gate,
  judge state and every adjustment. `GET /api/job/<id>/audit` recomputes each score from
  that trace and returns `reproducible: true/false`.

The legacy `virality.rank` / `apex.rank` functions remain as frozen reference code and for
old-job replay; the product never starts them.

## Layout

```
run.py            one entry point, port 4300 (CLI arg > CB_PORT > default)
START.bat         one-click Windows launcher (auto-installs Python if missing)
start.sh          macOS / Linux / Termux launcher
clipblitz/        the engine package (argon, pipeline, virality, cinema, rights, scout, clipbench, agent, server, ...)
web/              the single-file UI (vanilla HTML/CSS/JS, self-hosted fonts, PWA manifest)
plugin/           the agent plugin: MCP server, /cut command, skill (see plugin/README.md)
bin/              bundled ffmpeg + yt-dlp — nothing is ever downloaded at runtime
data/             jobs.json + clips + uploads (created on first run; never commit it)
SETUP.md          fresh PC, phone, Termux, YouTube OAuth
```

Ports on this machine: Studio **4300**. The classic ClipBlitz 4301 and B2 Pro X 4302 ports are retired; if they still run on an old install, they can run
side by side; each is self-contained).

## The other two screens

![Candidate lab — every runner-up, measured and judged](docs/shots/07-lab.png)

![Transcript timeline — waveform, markers, and the window you cut](docs/shots/08-transcript.png)

## Verify it yourself

Health, capability and LAN endpoints (the server is stdlib `ThreadingHTTPServer`):

```
curl http://localhost:4300/api/health      # engines, measured hardware, brains
curl http://localhost:4300/api/lan         # the phone address
```

Or press **Demo video** in the Studio — a generated test video runs the full pipeline
(transcribe, mine, judge, render) with whichever engine you selected.

The engine split and the learning loop have their own offline test scripts (stdlib only, no
network, no ffmpeg):

```
python scripts/test_emotion.py    # reaction vs laughter, all ten emotion labels, Hindi cues, diversity
python scripts/test_reframe.py    # focus path, 9:16 crop, real 1080x1920 render
python scripts/test_connect.py    # every provider in Connect, .env merge, routing validation
python scripts/test_argon.py      # windows, gate, judge, repair, editor pass, captions, face crop
python scripts/test_engines.py    # frozen legacy reference code (not exposed in the product)
python scripts/test_learning.py   # weights inert below 10 choices, +/-10% cap, rights gate holds
python scripts/test_agent.py      # MCP framing, provider pool, transcript cache, risk/licence/receipt
python scripts/test_trainer.py    # pretrain/post-train pairs, deterministic fit, holdout gate, CB_LAB off
python scripts/test_rights.py     # gate modes, source registry, override record, hold/resume, certificate + verifier
python scripts/test_scout.py      # metadata-only fetch, measured features, judgment pairs, holdout gate, MCP + CLI
python scripts/test_clipbench.py  # same split as the gate, ties are not wins, a losing model is reported as losing
python scripts/test_daily.py      # the timer never judges and never publishes; one cycle per day; notes reach the judge
python scripts/test_marketplace.py # one-command install, plugin manifest, tool table == code, bundle hygiene
```

## Use it from an agent

`plugin/` is a plugin for a coding agent: hand it a video and a number and it cuts the clips.

```
python -m clipblitz.agent cut episode.mp4 --clips 4 --json    # one shot, prints JSON
python -m clipblitz.agent risk <job_id>                       # what to check before publishing
python -m clipblitz.agent receipt <job_id>                    # write and show the edit receipt
python -m clipblitz.agent certificate <job_id>                # write and show the clearance certificate
python -m clipblitz.agent scout "podcast clips"               # metadata-only discovery for a niche
python -m clipblitz.agent clipbench --run                     # score every ranking claim on held-out pairs
python -m clipblitz.agent mcp                                 # the MCP server itself, on stdio
```

Install it in one command — `sh plugin/install.sh` or `plugin\install.bat` registers the
marketplace this repo publishes (`.claude-plugin/marketplace.json`, entry `clipblitz-studio`)
and installs the plugin; with no `claude` on PATH it prints the two commands to run by hand.
Working on the checkout itself, `claude --plugin-dir <studio>\plugin` loads it in place.

The MCP server exposes `cut_clips`, `job_status`, `job_clips`, `risk_report`, `edit_receipt`,
`learning_state`, `train_model`, `clearance_certificate`, `scout_search`, `scout_queue` and
`clipbench`.
If a Studio is listening on 127.0.0.1 it creates the job
through its own HTTP API (one writer for `data/jobs.json`); if not, the identical pipeline runs
in-process. `train_model` fits the local taste model and reports the gate decision; `scout_search`
and `scout_queue` are the metadata-only discovery surface; `clipbench` runs the scoreboard.
There is no publish tool and no judge tool, on purpose: editing is the plugin's job, the scout's
Make/Pass and keep-versus-reject calls stay in the studio, and publishing stays a human decision.

The ready-to-run Windows release carries `plugin/` next to the EXE, and the EXE is the same
entry point, so no Python is needed for the agent path either:

```
ClipBlitzStudio-server.exe --mcp      # the MCP server on stdio, exactly like the python one
ClipBlitzStudio-server.exe --tools    # the tool schemas as JSON
```

## License

MIT.
