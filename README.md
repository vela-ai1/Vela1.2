# Vela — a notch AI agent for Windows

Vela is a small, always-available assistant that lives at the top-center of your
screen like a notch. Summon it, type (or say) what you want, and it can actually
operate your PC — open apps, click, type, scroll, press shortcuts, take
screenshots and, with a vision model connected, look at your screen and work
through multi-step tasks.

The interface is a dark, minimal, iOS-like panel built with PySide6. It is
Windows-only and runs entirely from Python.

> Think of it as a lightweight local alternative to
> [freefall](https://github.com/walidboulanouar/freefall): voice + screen
> computer-use agent, with a macOS-style notch at the top of the screen.

---

## Download for Windows

Grab the latest build from **[GitHub Releases](https://github.com/vela-ai1/Vela1.2/releases/latest)** (v1.0.0):

| Asset | What it is |
| --- | --- |
| `Vela-Setup-1.0.0.exe` | Recommended installer for Windows 10/11 (64-bit). Per-user, no admin needed; bundles `Vela.exe`, `_internal\` and the offline voice model. |
| `Vela-1.0.0-portable-win64.zip` | Portable build — unzip anywhere and run `Vela.exe` (keeps `_internal\` beside it). |
| `Vela.exe` | Launcher only; needs the `_internal` folder from the portable zip next to it. |
| `models-base.en.zip` | Offline speech model for source checkouts — unzip into `models\base.en`. |

The compiled binaries and the ~145 MB speech model are attached to the release
instead of committed to git because GitHub rejects individual files over 100 MB
in the repository tree.

---

## Highlights

- **Notch UI** — frameless, always-on-top, translucent black pill that expands
  into an iOS-style panel on the monitor your mouse is on.
- **Instant commands** — common requests run locally with zero latency and need
  no API key.
- **Typing suggestions** — matching instant commands, plus matching apps, files
  and folders from a local system-wide index, appear as you type; pick one with
  the mouse or keyboard, or keep typing your own request.
- **Find anything** — `find budget`, `find resume.pdf`, `find projects` looks
  across your drives (skipping build/vendor caches) and opens or reveals the
  closest matches.
- **Vision agent** — connect any OpenAI-compatible chat endpoint that supports
  images; Vela takes a screenshot (with an optional faint 10% coordinate grid),
  asks for one JSON action at a time, and executes it with real mouse/keyboard
  input.
- **Voice built in** — hold `Ctrl+Shift+Space` to talk; the installer and
  `run.bat` checkout ship with offline speech recognition (bundled
  faster-whisper `base.en`) and offline Windows speech (SAPI). Spoken
  transcripts show the same suggestions as typing; no Whisper API key needed.
  The OpenAI Whisper API remains available as an option.
- **Safety gate** — risky actions (delete, send, pay, passwords, closing apps,
  running `.exe` files, …) pause for confirmation with a 60-second auto-cancel.
  Optional strict "confirm every action" and "dry run" modes.
- **Private by design** — settings and API keys live on your PC; keys are sealed
  with Windows DPAPI (only your Windows account can decrypt them). Screenshots
  are only sent to the model provider you configure, and only when a task needs
  the model.

---

## Requirements

- Windows 10 or Windows 11 (64-bit)
- **Installer build:** nothing else — download and run `Vela-Setup-1.0.0.exe`
- **From source:** Python **3.13** (3.11+ should also work)
- An internet connection only for cloud models, web searches, or OpenAI voice;
  offline voice and instant commands work without one

### Install the Windows build (no Python needed)

Download `Vela-Setup-1.0.0.exe` from
[GitHub Releases](https://github.com/vela-ai1/Vela1.2/releases/latest) (or run
`installer\Output\Vela-Setup-1.0.0.exe` if you built it locally).
It installs Vela per-user to `%LOCALAPPDATA%\Programs\Vela` with Start Menu and
optional desktop/startup shortcuts. Everything needed for instant commands,
screen use, system-wide search, offline speech recognition and offline
text-to-speech is bundled — including the `base.en` Whisper model under
`_internal\models\base.en`.

The packaged app stores its settings, logs and search index in
`%APPDATA%\Vela\`. If you previously ran the source build with Microsoft Store
Python, the first launch adopts that config (including DPAPI-sealed keys) once.

### Setup from source (fresh machine)

The easy way: double-click **`install.bat`**. It creates `.venv`, installs
dependencies and runs the offline self-test.

Manual setup (PowerShell / cmd from the `vela` folder):

```bat
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-voice.txt
.venv\Scripts\python.exe packaging\fetch_model.py
.venv\Scripts\python.exe -m vela --self-test
```

`requirements-voice.txt` includes the core requirements plus the voice and
packaging packages. `packaging\fetch_model.py` downloads the bundled offline
speech model (~145 MB) into `models\base.en`. Without them Vela still runs
instant commands, search and screen tasks; the Voice section explains what is
missing.

To build the standalone app and installer from source:

```bat
build_exe.bat        :: -> dist\Vela\Vela.exe (one-folder build, ~530 MB)
build_installer.bat  :: -> installer\Output\Vela-Setup-1.0.0.exe
```

`build_installer.bat` needs Inno Setup 6 (`winget install JRSoftware.InnoSetup`);
it looks in `.tools\InnoSetup`, `%LOCALAPPDATA%\Programs\Inno Setup 6` and
`%ProgramFiles(x86)%\Inno Setup 6`.

### Start Vela

Installer build: launch **Vela** from the Start Menu, or run `Vela.exe`.

Source checkout: double-click **`run.bat`** (or run
`.venv\Scripts\pythonw.exe -m vela`). Vela starts quietly in the system tray;
look for the small blue sparkle icon in the notification area. A single
instance runs at a time.

---

## Using Vela

| Action | How |
| --- | --- |
| Summon / hide the notch | `Ctrl+Space` (configurable in **Settings › General**) or click the tray icon |
| Send a request | Type in the notch and press `Enter` or the ↑ button |
| Collapse the notch | `Esc`, click outside it, or let the auto-collapse timer run (default 10 s) |
| Stop the running task from anywhere | Double-press `Esc` quickly |
| Push-to-talk | Hold `Ctrl+Shift+Space`, release to transcribe and run |
| Settings | Gear icon in the notch, or tray menu › **Settings…** |
| Quit Vela | Power button in the notch footer, or tray menu › **Quit Vela** |

When a task is running the notch shows a live activity feed: your request as a
bubble, Vela's short messages, and one row per step (Open, Click, Type, Press,
…). When it finishes, the summary appears at the bottom and the pill switches to
the collapsed state with a blue dot; it flashes green for "Done" and the pill
turns red while listening.

### Typing and speech suggestions

Start typing in the notch (or speak a command). Matching instant commands and
matching apps, files and folders from the system index appear in place of the
quick chips (the chips come back when the input is empty or nothing matches):

- **Mouse** — click a suggestion to run it, or click a template to fill it in.
- **Keyboard** — `↓`/`↑` highlights a suggestion, `Enter` runs the highlighted
  one (with none highlighted, `Enter` sends exactly what you typed), and `Tab`
  completes the highlighted/top suggestion into the input without running it so
  you can edit it first.
- **Templates** ending in `…` (`type …`, `search for …`) complete into the input
  so you can type the rest of your text/query.
- **Examples:** typing `open n` suggests `open notepad`; `chr` suggests
  `open chrome`; `se` suggests `search for …`; `close f` suggests
  `close file explorer`; `vol` suggests `volume up`/`volume down`. Typing
  `budget` suggests `open budget_2026.xlsx` (and other matching files/folders);
  `find budget` suggests files and folders named like it.
- **System index** — on startup Vela scans Start Menu shortcuts, installed
  apps, your user folders and local drives in the background, skipping vendor
  and build caches (`node_modules`, `vendor`, `dist-packages`, `site-packages`,
  `obj`, `debug`, `release`, …). Results are cached in
  `%APPDATA%\Vela\system_index.json` and refreshed on launch and every 5
  minutes while running. The first scan takes a few seconds; the cache loads
  instantly on later launches.
- **Free-form payloads** (`type hello`, `search for cute cats`) show no
  suggestions and behave as usual (instant command or model task).
- **By voice** — the transcript is placed in the input with its suggestions
  shown. Confident instant commands run immediately, except `open <name>` where
  `<name>` is only an index guess (not a known app): that stays visible so you
  can pick the right match. Auto-run tasks put the transcript into a task
  instead of the input.

### First run

On first launch Vela shows a short welcome message in the notch. No API key is
required to try instant commands. To unlock open-ended tasks, open **Settings**
and choose a provider.

---

## Instant commands (no API key needed)

Vela parses these locally and runs them immediately through the same safety
gate and action executor as model actions:

- **Open things** — `open notepad`, `open chrome`, `open calculator`,
  `open file explorer`, `open downloads`, `open c drive`, `open this pc`,
  `open https://example.com`, `open resume.pdf` (any file/folder name known to
  the system index, quoted paths, Start Menu shortcuts, app paths in the
  registry, `PATH` apps, Windows Settings pages like `open bluetooth` or
  `open display`).
- **Find anything** — `find budget`, `find resume.pdf`, `find projects`,
  `search files for invoice`, `look for photos`. Finds the closest matching
  files and folders across indexed drives and opens the top match (the reply
  lists up to three matches with their full paths).
- **Close apps** — `close notepad`, `close file explorer`, `quit calculator`.
  Vela politely asks the app's windows to close (`WM_CLOSE`) and always asks
  for your confirmation first.
- **Search** — `search for the weather in Paris`, `google cute cats`.
- **Type** — `type hello world` (text is typed into the currently focused
  field, including newlines if you paste them).
- **Keys** — `press ctrl+s`, `press win+d`, `copy`, `paste`, `cut`, `undo`,
  `redo`, `select all`, `save`, `print`, `find`, `new tab`, `close tab`,
  `next tab`, `go back`, `full screen`, `maximize`, `switch window`, `lock`,
  `task manager`, `run dialog`, `emoji`, `notifications`, `quick settings`, …
- **Mouse** — `click`, `double click`, `right click`, `middle click` act at the
  current cursor position.
- **Scroll** — `scroll down`, `scroll up a bit`, `scroll down 12` (also inside
  an app after clicking it).
- **Screenshots** — `take a screenshot` saves a PNG of the monitor under the
  cursor to `Pictures\Vela`.
- **Volume / media** — `volume up`, `volume down 3`, `mute`, `play`, `pause`,
  `next track`, `previous track`.
- **Help** — `help` lists what Vela can do.

Combine simple steps with `and`, `then` or a semicolon:
`open notepad then type hello there`, `open chrome and search for cute cats`.

Anything Vela cannot parse as an instant command goes to the connected model.

---

## Connecting a model (for smarter tasks)

Open **Settings** (gear in the notch or tray menu) and fill in **Model**:

| Provider | Base URL | Suggested vision model | Key needed |
| --- | --- | --- | --- |
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` | Yes |
| NVIDIA (build.nvidia.com) | `https://integrate.api.nvidia.com/v1` | `minimaxai/minimax-m3.1-flash` | Yes |
| OpenRouter | `https://openrouter.ai/api/v1` | `openai/gpt-4o-mini` or another vision model | Yes |
| Google Gemini | `https://generativelanguage.googleapis.com/v1beta/openai` | `gemini-2.0-flash` | Yes |
| Ollama (local) | `http://127.0.0.1:11434/v1` | `qwen2.5vl:7b` | No |
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat` | Yes |
| Custom | any OpenAI-compatible `/v1` endpoint | anything vision-capable | Usually |

Steps:

1. Pick a provider; the base URL and a default model fill in automatically.
2. Adjust the **Model** name if you like. For NVIDIA, paste a model ID from
   `build.nvidia.com` (or keep a suggested one shown in the model tooltip);
   good vision choices include `minimaxai/minimax-m3.1-flash`,
   `qwen/qwen4-35b-a3b` and `nvidia/nemotron-3.5-super-vl-120b-a12b`.
3. Paste your API key and press `Enter` (or click elsewhere). **Keys are saved
   separately for each provider** and encrypted with Windows DPAPI inside
   `config.json`; they are never written in plain text and switching providers
   does not overwrite another provider's key. An older single saved key is
   migrated automatically to its matching provider (by the saved provider, or
   by base URL when that points at another built-in provider; Vela then
   switches to that provider and its default model if the old model was only
   the previous provider's default). If a provider has an environment variable
   set (e.g. `OPENAI_API_KEY`, `NVIDIA_API_KEY`, `OPENROUTER_API_KEY`,
   `GEMINI_API_KEY`), Vela can use that
   too when no key is saved for that provider. NVIDIA keys from
   `build.nvidia.com` start with `nvapi-`.
4. Optionally click **Test connection** to confirm the URL, key and model work.
5. Close Settings — everything saves automatically.

Per-provider hints for vision tasks:

- **Show coordinate grid to the model** (on by default) overlays a faint 10%
  grid with labels on the screenshot. It noticeably improves click accuracy on
  most models. Turn it off if you prefer clean screenshots.
- **Max steps per task** limits how many actions Vela may take in one request
  before it stops and reports back.
- Choose a **vision-capable** model for screen tasks; text-only models cannot
  see the screenshot.

### How the agent works

For non-instant requests Vela:

1. Captures the monitor under the mouse cursor (downscaled to 1280 px wide,
   JPEG, optional grid), plus open window titles and cursor position.
2. Sends a strict system prompt and the screenshot to your chat-completions
   endpoint and expects exactly one JSON object per turn:
   `{"thought": "...", "say": "...", "action": {...}}`.
3. Normalizes the action, checks the safety gate, shows it in the feed, and
   executes it with real input (`SendInput`, cursor movement, clipboard typing
   for Unicode text).
4. Repeats with a fresh screenshot until the model calls `finish`, the step
   limit is reached, the request is stopped, or you cancel. Older screenshots
   are compacted out of the history to keep requests small.

Supported actions: `click` (left/right/middle, optional count), `drag`, `move`,
`type`, `key`, `scroll`, `wait`, `open`, `close_app`, `focus_window`,
`screenshot`, `ask` (Vela asks you a question in the notch and waits for your
reply), and `finish`.

---

## Voice (built in, offline)

Vela ships with offline voice out of the box: speech recognition runs locally
with faster-whisper and a bundled `base.en` model, and spoken replies use the
built-in Windows voice (SAPI) — no extra download and no Whisper API key.

- **Installer build:** already included and enabled on first launch.
- **Source checkout:** `.venv\Scripts\python.exe -m pip install -r requirements-voice.txt`
  and `.venv\Scripts\python.exe packaging\fetch_model.py` (the repo keeps the
  ~145 MB model out of git).
- **Existing configs:** when Vela upgrades an older config, bundled voice is
  turned on once; switching it off in Settings is remembered.

Enable or tune it in **Settings › Voice**:

- **Enable voice input** — turns on the microphone button and push-to-talk.
- **Speech recognition** — `On this PC (bundled, offline)` uses the included
  `base.en` model; `OpenAI Whisper API` sends audio to OpenAI instead and needs
  an API key (it reuses your OpenAI key automatically when OpenAI is your chat
  provider).
- **Whisper model** — bundled local model name (default `base.en`; the offline
  check expects this model). The OpenAI API mode keeps its model field.
- **Whisper API key** — only used when the chat provider is not OpenAI.
- **Speak replies aloud** — reads Vela's messages with the built-in Windows
  voice (SAPI via pyttsx3).

Ways to talk:

- Click the **microphone** icon in the notch to start/stop recording.
- **Hold `Ctrl+Shift+Space`** anywhere to push-to-talk; release to transcribe.
  The transcript appears in the input with suggestions; confident instant
  commands run right away, while an `open <name>` that only matched the system
  index waits for you to pick the suggestion. (`Ctrl+Shift+Space` is also one
  of the summon-hotkey choices in General; if you select it there, the summon
  hotkey and push-to-talk will compete — keep the default `Ctrl+Space` for
  voice use.)

To verify the offline voice stack (from a terminal):

```bat
.venv\Scripts\python.exe -m vela --voice-check %TEMP%\vela_voice_check.json
dist\Vela\Vela.exe --allow-multiple --voice-check %TEMP%\vela_voice_check.json
```

It synthesizes a short test sentence, transcribes it with the bundled model,
speaks a confirmation and writes a JSON report (exit code 0 when both STT and
TTS work). If the audio device is busy or no microphone is present, Settings ›
Voice and the Diagnostics log show the exact error.

---

## Safety

Vela is designed to ask before doing anything consequential:

- **Confirmation card** — when a step is considered risky, the notch shows an
  amber card with the action and the reason, plus **Cancel** and **Allow**
  buttons. It counts down from 60 seconds and auto-cancels if you do not answer.
  Pressing `Esc`, collapsing the notch, or stopping the task declines it.
- **What triggers a confirmation** — sensitive keywords in the plan, action or
  model reasoning (passwords, payments, cards, banking, delete, send, confirm,
  overwrite, sign in, install, shutdown, …), opening executable/script files,
  every `close_app` action, and anything when **Confirm every action** is on.
- **Confirm every action** — strictest mode: approve every click, key, scroll
  and typing step first.
- **Dry run** — Vela plans and shows the steps but does not move the mouse or
  type. Useful for testing a model safely.
- **Stop** — the red **Stop** button in the notch, `Esc`, `Ctrl+Space` toggle,
  or double-`Esc` from any app cancels the running task immediately.
- **Window scope** — the model only receives the screenshot of the monitor
  under your mouse and a list of visible window titles.

No software safety gate is perfect. Keep **Ask before risky actions** on, use
**Dry run** when trying a new model, and supervise tasks that touch important
files or accounts.

---

## Processes, memory and files

### What runs (so you can watch memory)

Vela is a plain Python/Qt app — no Windows service, driver, scheduled task,
background updater or telemetry agent.

| How you start it | Processes in Task Manager | What they are |
| --- | --- | --- |
| `run.bat` / Start with Windows (normal) | `pythonw.exe` + `pythonw3.13.exe` | `pythonw.exe` is the tiny `.venv` launcher stub (~8 MB working set, ~2 MB private). Its child `pythonw3.13.exe` is the real Vela process — watch this one for memory/CPU |
| `.venv\Scripts\python.exe -m vela` (terminal) | `python.exe` + `python3.13.exe` | The same pair, plus a console window (used with `--debug` when you want to see output) |
| Optional packaged `.exe` | `Vela.exe` | Single process; not built by default |

- **Typical memory on this machine:** the GUI process (`pythonw3.13.exe`) uses
  about **85–95 MB working set** (~50 MB private) at idle right after launch.
  Expect 120–200 MB while working with a large feed/history or high-DPI/mixed
  monitors; it drops back after tasks finish. Quitting releases both processes.
- **Voice is the biggest extra:** if you install `requirements-voice.txt` and
  use local faster-whisper, the Whisper model loads inside the same GUI process
  (roughly 150–600 MB more for `base.en`, more for larger models) and is cached
  on disk. Without voice extras installed, none of that is loaded.
- **Threads, not processes:** the AI task runner, transcription worker and
  hotkey listener are threads inside the GUI process. Apps Vela opens for you
  (Notepad, Chrome, Explorer, …) are ordinary separate apps launched on your
  behalf, not Vela processes.
- No admin rights are needed or requested.

**Check it in Task Manager:** open Task Manager → **Details** tab → look for
`pythonw.exe` and `pythonw3.13.exe` (add the *Working set (memory)*, *Private
bytes* and *CPU* columns via the column header). Ignore `pythonw.exe`'s tiny
footprint; select `pythonw3.13.exe` for real usage. In **Processes**, you can
also group by name; memory is shown there per process.

**Check it in PowerShell** (filters to Vela's processes only, so other Python
apps are not confused with it):

```powershell
Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'vela' } | ForEach-Object {
    $p = Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue
    [pscustomobject]@{
        Id = $_.ProcessId; Name = $_.Name
        MemoryMB = [math]::Round($p.WorkingSet64 / 1MB, 1)
        PrivateMB = [math]::Round($p.PrivateMemorySize64 / 1MB, 1)
        Started = $_.CreationDate; CommandLine = $_.CommandLine
    }
} | Format-Table -AutoSize
```

Quick one-liner (all Python GUI processes):

```powershell
Get-Process pythonw,pythonw3.13 -ErrorAction SilentlyContinue |
  Select-Object Id,ProcessName,@{n='MB';e={[math]::Round($_.WorkingSet64/1MB,1)}},Path
```

**Stopping it:** use the **power (Quit) button** in the notch footer, tray menu
› **Quit Vela**, or `Stop-Process -Id <pid>` on the Vela `pythonw3.13.exe`
child process. A normal quit saves settings, removes the tray icon and releases
hotkeys/hooks. Killing only the little `pythonw.exe` stub does not stop the
real child. A second launch exits immediately (single-instance mutex).

### Files, folders and registry entries it creates

| Path | What it is | Notes |
| --- | --- | --- |
| `%APPDATA%\Vela\config.json` | Settings, preferences, encrypted API keys | Auto-saved atomically. Model keys are stored separately per provider, only as DPAPI blobs bound to your Windows account. `config.json.bak` is kept if an existing config file is corrupt. Delete the file to reset Vela (this also removes saved keys). |
| `%APPDATA%\Vela\logs\vela.log` | Main log: startup/shutdown, tasks, errors, crash tracebacks | Rotating: up to 1 MB per file; keeps `vela.log`, `vela.log.1`, `vela.log.2` (3 files max). See [Logs, diagnostics & crashes](#logs-diagnostics--crashes). |
| `%USERPROFILE%\Pictures\Vela\Screenshot YYYY-MM-DD HHMMSS.png` | PNG from `take a screenshot` / the `screenshot` action | Created only when you take a screenshot. |
| `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\Vela` | Auto-start registry value | Written only when **Start with Windows** is enabled; removed when disabled. Points at `.venv\Scripts\pythonw.exe "…\run_vela.pyw"`. |
| `.venv\` in the project folder | Python 3.13 virtual environment + packages | Created by `install.bat`; safe to delete/rebuild. |
| `%USERPROFILE%\.cache\huggingface\...` | faster-whisper speech model cache | Only if optional voice extras are installed and local STT is used. |

> **Where is `%APPDATA%` on this PC?** With the Microsoft Store build of
> Python 3.13, Windows redirects `%APPDATA%` for this app to:
> `%LOCALAPPDATA%\Packages\PythonSoftwareFoundation.Python.3.13_qbz5n2kfra8p0\LocalCache\Roaming\Vela`.
> That is where `config.json` and the `logs` folder really live on this
> machine. Vela detects this package redirection and uses the real folder, so
> **Settings › Diagnostics** shows the exact path and **Reveal log file** works.
> Other machines may use a normal `C:\Users\<you>\AppData\Roaming\Vela`; the
> path shown in Settings is always the one actually in use.

**Runtime-only (no files):** the single-instance mutex
`Local\Vela.Notch.Agent.v1`; global hotkeys (`RegisterHotKey`) and the low-level
keyboard hook while Vela runs; in-memory screenshots (sent only to your
configured model when a task needs it). Vela creates nothing in `Program Files`
or `C:\Windows`, and installs no service or scheduled task.

### Uninstall / start fresh

1. Quit Vela (power button in the notch footer or tray › **Quit Vela**).
2. If **Start with Windows** was on, turn it off in Settings › General first (or delete the `Vela` value under `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`).
3. Delete `%APPDATA%\Vela` (settings, logs) and, if you want, `%USERPROFILE%\Pictures\Vela` (screenshots). Remove the project folder with its `.venv` if you no longer want Vela.

---

## Logs, diagnostics & crashes

Vela always keeps a small rotating log at the path shown in **Settings ›
Diagnostics** (normally `%APPDATA%\Vela\logs\vela.log`; with Store Python it is
under the package's `LocalCache\Roaming\Vela\logs\vela.log`).
Normal mode records `INFO` events only. Detailed `DEBUG` events are off by
default because they are noisy and grow faster.

**Turn on detailed logs when something goes wrong:**

- **In the app:** **Settings › Diagnostics** → **Verbose logging**. It takes
  effect immediately (no restart) and stays set across launches. The same
  section shows the **full log-file path** (select it to copy) and has
  **Reveal log file**, which opens Explorer with `vela.log` selected; if
  Explorer opens behind other windows, copy the shown path into the address bar.
  Turn Verbose logging off when you are done.
- **From a terminal:** `.venv\Scripts\python.exe -m vela --debug` (verbose log
  plus console output). `run.bat --debug` passes the flag to the quiet launcher
  as well, though `pythonw` has no visible console.

**What gets logged automatically:**

- **Uncaught Python errors/crashes** in the UI, main thread or worker threads
  are always written to `vela.log` with a full traceback
  (`CRITICAL vela.crash: Crash (...)`), even with Verbose logging off. For
  main-thread errors Vela also shows a tray notification: *“Vela hit an
  unexpected error — details were saved to vela.log.”*
- Startup/shutdown, submitted tasks (without request text), task completion,
  voice errors and other normal events at `INFO` level.
- Verbose mode adds detailed `DEBUG` events (window/focus, task steps, tool
  details, planner/HTTP diagnostics).

**What is not caught:** a hard native crash (faulty GPU driver, native DLL,
power loss) cannot be intercepted by Python. For those, check **Event Viewer →
Windows Logs → Application** for an `Application Error` entry around the crash
time, and keep the end of `vela.log`.

**Privacy:** Vela does not write API keys into the log (keys live only as
DPAPI-encrypted per-provider entries in `config.json` and are sent only to the
selected provider). Verbose logs can contain task/error details; review before
sharing them.

**Quick crash report recipe:** enable Verbose logging → reproduce the problem →
wait for the tray error or the crash → click **Reveal log file** (or copy the
path shown in Settings › Diagnostics) → copy the last 100–200 lines of
`vela.log` (and `vela.log.1` if the crash happened just before rotation) → attach
them to your report along with what you did.

---

## Privacy and network

Network traffic: Vela only contacts the model/STT endpoint you configure (and
Google for `search for ...` links opened in your browser). The selected
provider's API key is sent only to that provider as an `Authorization: Bearer`
header; keys saved for other providers stay unused. Local Ollama and local
faster-whisper modes work offline.

---

## Command line flags

Run with `.venv\Scripts\python.exe -m vela ...`:

`, or `Vela.exe ...` for the packaged build:

| Flag | Effect |
| --- | --- |
| `--version` | Print version and exit |
| `--self-test` | Run offline backend self-tests and exit (17 checks) |
| `--debug` | Verbose logging to console + `vela.log` |
| `--preview [idle\|done\|confirm\|error\|welcome\|collapsed]` | Open the notch with sample content (UI development / screenshots; stays pinned open) |
| `--settings` | Open the Settings panel on launch |
| `--allow-multiple` | Internal: bypass the single-instance lock (used by previews and CLI checks) |
| `--voice-check OUT.json` | Internal diagnostic: synthesize → transcribe → speak a test sentence, write JSON report, exit 0 on success |
| `--quit` | Ask a running Vela instance to exit gracefully (used by the installer/uninstaller) |

For troubleshooting startup, run
`.venv\Scripts\python.exe -m vela --debug` from a terminal so Python errors
are visible, or read the log file path shown in **Settings › Diagnostics**.

---

## Project layout

```
vela/
  run.bat, install.bat         Windows launchers
  build_exe.bat                PyInstaller build -> dist\Vela\Vela.exe
  build_installer.bat          Inno Setup build -> installer\Output\Vela-Setup-1.0.0.exe
  run_vela.pyw                 pythonw launcher (also used by Start with Windows)
  requirements.txt             core dependencies
  requirements-voice.txt       core + bundled voice + packaging dependencies
  packaging/
    vela.spec                  PyInstaller one-folder spec (bundles models\base.en)
    fetch_model.py             download bundled faster-whisper base.en (~145 MB)
    make_icon.py               render assets\vela.ico + vela-256.png
  installer/Vela.iss           Inno Setup script (per-user install, shortcuts)
  models/base.en/              bundled offline speech model (git-ignored, ~145 MB)
  vela/
    app.py                     startup, controller, CLI flags, hotkeys/tray, log reveal
    config.py                  settings schema (incl. voice migration), atomic load/save, key migration
    paths.py, secrets.py       data locations (incl. Store Python redirection, legacy adoption), DPAPI sealing
    log.py, theme.py           logging/crash hooks, iOS dark palette + geometry
    api/                       API / MODEL LAYER
      providers.py             provider presets (OpenAI, NVIDIA, OpenRouter,
                               Gemini, Ollama, DeepSeek, Custom)
      client.py                OpenAI-compatible HTTP client + connection test
      prompt.py                computer-use system prompt
      response.py              reply JSON extraction + action normalization
    core/                      AGENT LOGIC
      agent.py                 task runner (instant commands + vision loop)
      commands.py              instant command parser, find, typing/speech suggestions
      indexer.py               system-wide search index (apps/files/folders, faster-whisper-free JSON cache)
      actions.py, safety.py    action execute/describe + confirmation rules
      voice.py, tts.py         offline recording/STT (bundled model) and SAPI speech
    ui/                        INTERFACE
      notch.py                 pill, expanded panel, suggestions, confirm card
      settings.py              Settings (Model, Voice, Behaviour, General, Diagnostics)
      widgets.py, icons.py     controls + vector icons
      tray.py                  tray icon/menu
    winapi/                    WINDOWS INTEGRATION
      input.py, hotkeys.py, screenshot.py, windows.py,
      apps.py, dpi.py, single_instance.py
    selftest.py                offline self-tests (17 checks)
```

### Where to look when troubleshooting

| Symptom | Files to check |
| --- | --- |
| Notch layout, typing suggestions, toggles, Quit button | `ui/notch.py`, `ui/widgets.py`, `ui/icons.py` |
| Settings panel, provider dropdown, API key fields, Diagnostics | `ui/settings.py`, `ui/widgets.py` |
| Wrong provider, rejected key, invalid model, network/HTTP errors | `api/providers.py`, `api/client.py`, `config.py` |
| Model replies not parsed / wrong action normalization | `api/response.py`, `api/prompt.py` |
| Task loop, steps, confirmation timing, stopping tasks | `core/agent.py`, `core/safety.py` |
| Wrong clicks, typing, keys, scrolling, opening/closing apps | `core/actions.py`, `winapi/input.py`, `winapi/apps.py` |
| Hotkey doesn't summon, tray menu, Quit | `app.py`, `winapi/hotkeys.py`, `ui/tray.py` |
| Logs missing, verbose logging, crash tracebacks, log path | `log.py`, `paths.py`, `app.py` |
| Startup with Windows / single instance | `app.py`, `winapi/single_instance.py` |
| Offline test failures | `selftest.py` |

---

## Troubleshooting

- **Nothing happens on `Ctrl+Space`** — another app may already own that
  hotkey. Vela shows a tray notification when its hotkey cannot be registered;
  pick another combination in **Settings › General** (`Ctrl+Alt+Space`,
  `Ctrl+Shift+Space`, `Alt+Shift+Space`).
- **"Instant commands only · add a model in Settings"** — no usable model
  configuration/key. Open Settings, choose a provider, paste a key, and use
  **Test connection**.
- **401 / authentication errors** — re-paste the API key for the selected
  provider; make sure the provider, base URL and model match that key. Keys are
  stored separately per provider, so switching providers keeps each key. For
  OpenRouter/Gemini/NVIDIA the key must be created on that provider's site.
- **NVIDIA (build.nvidia.com) errors** — paste a key generated on
  `build.nvidia.com` (`nvapi-…`) with the **NVIDIA (build.nvidia.com)** provider
  selected. Confirm the **Model** ID exactly matches a model in the NVIDIA
  catalog, then click **Test connection**.
- **Reveal log file didn't come forward** — Explorer may have opened behind the
  always-on-top notch or Settings window. Copy the full path shown in
  **Settings › Diagnostics › Log file** into File Explorer's address bar.
- **Model replies it cannot see images** — pick a vision model. `deepseek-chat`
  and some local models are text-only.
- **The notch appeared on the wrong monitor** — Vela opens on the monitor where
  the mouse cursor is; move the cursor to the desired monitor and press the
  hotkey again.
- **A click landed in the wrong place** — keep the coordinate grid enabled and
  try a stronger vision model; remember screenshots are downscaled to 1280 px
  wide before being sent.
- **App runs twice / exits immediately** — Vela is single-instance by design;
  launching it again just exits. Use the tray icon or the hotkey.
- **Microphone/voice not working** — in the installer build voice is bundled; in
  a source checkout install `requirements-voice.txt` and run
  `packaging\fetch_model.py`. Check Windows microphone privacy permissions, then
  run `--voice-check` (see **Voice**) to see the exact error. You can always
  switch to the OpenAI Whisper API in Settings.
- **Start with Windows doesn't launch** — the toggle writes
  `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\Vela` pointing at your
  `.venv\Scripts\pythonw.exe` and `run_vela.pyw`. If you move the project
  folder, toggle it off and on again.
- **Reset settings** — quit Vela and delete the `config.json` whose full folder
  is shown in **Settings › Diagnostics › Log file** (normally
  `%APPDATA%\Vela\config.json`; delete the folder next to `logs\vela.log`, or
  rename the file). All per-provider API keys are inside that file and will be
  removed too. To clear just one provider's key, replace it in Settings › Model.

---

## Notes and limits

- Windows only (uses Win32 APIs: `SendInput`, low-level keyboard hook,
  `RegisterHotKey`, DPAPI, HKCU Run).
- The agent is screenshot-driven, one action per model turn; tasks that need
  many steps take time proportional to the number of model calls.
- Instant commands are intentionally conservative: closing apps and risky model
  actions always ask for confirmation.
- No bundled telemetry, accounts, or cloud service of its own.

Build outputs live on `D:` (or wherever you clone): `dist\Vela\Vela.exe`
(one-folder PyInstaller build with bundled offline voice model) and
`installer\Output\Vela-Setup-1.0.0.exe` (Inno Setup installer). Both `build/`,
`dist/`, `models/`, `.tools/` and installer output are git-ignored.
