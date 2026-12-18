# Desktop interface (UI) guide

This guide is written for non-technical users of the UniConvert desktop
interface, as well as engineers who need to launch, extend, or troubleshoot it.
The interface only handles task queuing, option collection, status display, and
local diagnostic packaging; decoding and conversion remain the responsibility
of the core package. The interface does not reimplement any reader or writer
logic.

> All conversion happens locally on the machine: the interface starts no
> background service, embeds no browser component, and never uploads samples or
> outputs anywhere. The feedback diagnostic package is likewise generated only
> as a local ZIP; whether to send it, and to whom, is decided manually by the
> user.

## 1. Install and launch

### Prerequisites

- Python 3.10 or newer.
- The interface components are optional dependencies: the core package can be
  installed without PySide6; install the `ui` extra when the desktop interface
  is needed.

```bash
# inside a source checkout
python -m pip install '.[ui]'
```

If launched without the interface dependencies installed, the program shows an
explicit install hint instead of an obscure missing-module stack:

```text
UniConvert's interface requires PySide6 Essentials, which is not installed in the current environment.
Install the interface components: pip install 'uniconvert[ui]'
Or install directly: pip install 'PySide6-Essentials>=6.8,<7'
```

### Launch

After installation, two equivalent entry points are provided:

```bash
uniconvert-ui                       # console script
python -m uniconvert.ui.app          # module entry point
```

On Linux you can also use the repository script to set up a virtual
environment and launch:

```bash
./packaging/linux/run.sh            # desktop interface
./packaging/linux/run.sh --cli formats   # fall back explicitly to the command line
```

Headless check without a desktop session:

```bash
QT_QPA_PLATFORM=offscreen python -m uniconvert.ui.app --smoke-seconds 0
```

## 2. Typical workflow

1. **Add samples**: drag an acquisition file or the whole `.D` directory into
   the drop area on the left, or click "Add files" / "Choose directory".
2. **Choose output location**: pick a folder under "Output directory"; if left
   empty, outputs go to the working directory where the program was launched
   (not automatically next to the sample).
3. **Choose output format**: mzML spectra, MS1/MS2 peak tables, MGF, MSP, CSV,
   or ABF1 chromatographic channels.
4. **Adjust options**: read options, format-specific options, and the overwrite
   toggle (see section 4).
5. **Start conversion**: click "Start"; tasks enter the queue and are scheduled
   according to the concurrency setting.
6. **View progress**: the queue table shows status, stage, progress, speed,
   elapsed time, and ETA; the top summary counts queued/running/succeeded/
   failed/skipped.
7. **Open results**: select a succeeded task; "Open result" opens it with the
   system default application, "Reveal result" selects the file in the file
   manager.
8. **Handle failures**: a failed or cancelled task can be retried ("Retry"
   re-queues it with the original options); "Clear completed" removes
   succeeded/cancelled/skipped entries; failed entries are kept for review.
9. **Feedback and diagnostics**: when a problem occurs, click "Feedback" in the
   top-right to generate a local diagnostic ZIP (see section 6).

### Task status

| Status | Meaning |
| --- | --- |
| Queued | Enqueued, waiting to be scheduled |
| Reading | Acquisition opened, metadata read |
| Converting | Streaming read and write |
| Writing | Outputs persisted; finalizing validation/location |
| Succeeded | Output committed to the target path |
| Failed | Conversion did not complete; error category and message shown in the detail area |
| Cancelled | User requested cancellation, or cooperative exit on close |
| Skipped | Reserved status; not produced in the current flow |

The progress denominator is used only when the reader reports a trustworthy
scan count; when MS1/MS2 subsets and ABF channels cannot be aligned to scan
counts, progress shows a pending state and **no percentage is fabricated**. An
ETA is likewise given only when the total count is trustworthy. A prolonged
absence of heartbeats marks the task as "unresponsive", but the program does
not automatically kill slow tasks.

## 3. Inputs and formats

The interface format list matches the core writer registry:

| Format id | Interface label | Description |
| --- | --- | --- |
| `mzml` | mzML spectra | Standard mass-spectrum exchange format |
| `ms1` | MS1 peak table | MS1 spectra only |
| `ms2` | MS2 peak table | MS2 and above spectra only |
| `mgf` | MGF peak list | Peak-list text |
| `msp` | MSP library | Spectrum-library text |
| `csv` | CSV peak table | Tabular text |
| `abf` | ABF1 chromatographic channels | Lossy chromatographic channel export; does not store mass spectra |

Supported container layouts, decoded fields, and scientific boundaries on the
input side are in [FORMAT_SUPPORT.md](FORMAT_SUPPORT.md); ABF1 quantization,
grid, and resampling limits are in [ABF.md](ABF.md).

## 4. Options

### Read options

- **Centroid spectra only**: passes a `centroid` request to the reader; if a
  backend does not support it, that backend applies its own rules rather than
  silently replacing channels.
- **High-resolution acquisition hint**: passes an `hrms` hint to the reader;
  some backends ignore it.

### mzML options

- **Binary compression**: zlib compression or none.
- **Numeric precision**: 32-bit or 64-bit float.

### ABF options

- **Sample rate (Hz)**: 0 is the default; a value greater than 0 requests the
  given rate.
- **Allow linear resampling (lossy)**: linear interpolation is performed only
  when explicitly checked.
- **Uniform point count**: 0 is the default; a value greater than 0 specifies
  the target point count.

ABF1 is a lossy chromatographic channel export; quantization, resampling, and
grid compatibility follow [ABF.md](ABF.md).

### General options

- **Overwrite existing output files**: when unchecked, an existing target
  reports "output already exists" and is not silently overwritten.

## 5. Local logs

- The log file is `uniconvert-ui.log` under the local state directory; it
  rotates at 1 MiB and keeps 5 backups.
- State directory resolution order: environment variable
  `UNICONVERT_UI_STATE_DIR` → `UNICONVERT_STATE_DIR` → platform convention
  directory (Windows `%APPDATA%/uniconvert`, macOS
  `~/Library/Application Support/uniconvert`, Linux
  `$XDG_CONFIG_HOME/uniconvert` or `~/.config/uniconvert`).
- Logs record only metadata, counts, stage labels, error categories, and error
  messages; spectrum/chromatogram array values and raw bytes never enter the
  log.
- The interface "Logs" button opens the current log file with the system
  default application.

## 6. Feedback diagnostic package

Feedback is always packaged locally and is not uploaded automatically. Click
"Feedback" to open the diagnostics window, where you can fill in the issue
category, description, and reproduction steps, preview the manifest and entry
sizes, then choose a local path to export the ZIP.

### ZIP entries

| Entry | Content |
| --- | --- |
| `feedback.txt` | Category, feedback description, reproduction steps (redacted) |
| `metadata.json` | App version, Python/platform summary, short commit hash (no repository path), task status summary, redaction flags, warnings |
| `tasks.json` | Anonymized snapshot of queued tasks (status, counts, stage, error category, etc.) |
| `ui_state.json` | A small UI state summary (e.g., window title), redacted |
| `recent.log` | Tail of the runtime log (optional, capped at 256 KiB, redacted) |
| `screenshot.png` | Main-window screenshot (optional); if capture fails, falls back to plain text and records this in the manifest |
| `MANIFEST.json` | Name, size, inclusion status, and notes for each entry |

The package **does not** contain raw acquisition samples, converted outputs,
sidecar files, or the source tree. The description is required, up to 8000
characters; writing uses a temporary staging area plus atomic replacement, so a
failure leaves no half-written package and never overwrites an existing
diagnostic package.

### Redaction and current limits

Redaction enabled by default: local absolute paths are replaced with
placeholders; sample/directory basenames are replaced with anonymous IDs;
token/credential/password-like values in option values and messages are masked.

Limits that must be stated honestly:

- **Screenshots are not pixel-level redacted**: path/name checklists apply to
  text entries only; if a full path appears in the screenshot bitmap it is not
  masked. Review the screenshot content manually before sending; in sensitive
  environments you can uncheck "Include window screenshot".
- The following text forms can still leave fragments in the current version;
  review manually before export: credential tails in the form
  `Authorization: Bearer <token>`; quoted JSON fragments (e.g.,
  `"api_key": "..."`); paths containing spaces or Chinese, fragments after the
  space; acquisition directory names written directly in the body (e.g.,
  `copper.D`).
- Credential strings inside dictionary values are treated as free text and carry
  the same tail-residue risk as the previous item.

## 7. UI architecture and threading model

UI code lives in `src/uniconvert/ui/`, layered as follows:

| Module | Responsibility | Qt-dependent? |
| --- | --- | --- |
| `app.py` | App entry, argument parsing, QApplication and theme assembly; shows install hint when UI dependencies are missing | Runtime dependency |
| `main_window.py` | Main window, settings controls, native dialogs, signal bridging, wiring to the task manager | Yes |
| `widgets.py` | Drop area, task table model and delegate (no per-row widgets) | Yes |
| `tasks.py` | Qt-independent task queue, state machine, thread pool, heartbeat monitor, rate/ETA, persistent logging | No |
| `worker.py` | Conversion adapter to the core: metadata pre-check, progress/stage callbacks, cooperative cancellation, error categorization, local open/reveal helpers | No |
| `feedback.py` | Qt-independent diagnostic snapshot collection, redaction, manifest, and atomic packaging | No |
| `feedback_dialog.py` | Feedback dialog: category, description, options, manifest preview, save selection | Yes |
| `theme.py` | Colors, fonts, corner radius, and global QSS tokens | Binding deferred to `apply_theme` |

Threads and events:

- Conversion runs in `ThreadPoolExecutor` worker threads; the heartbeat monitor
  is a separate daemon thread.
- Worker/monitor threads only produce immutable task snapshots, delivered to
  the main thread through Qt Signal to refresh the UI; exceptions in callbacks
  are isolated and do not terminate the worker thread.
- Cancellation is cooperative: queued tasks are marked cancelled immediately;
  running tasks are set with a cancellation event that the core polls at
  spectrum boundaries, before/after ABF materialization, and before output
  commit. In-flight native decode blocks cannot be force-killed; they are
  released only at the next Python boundary.
- On window close, the task manager waits a bounded time for running tasks,
  then releases the thread pool; a stuck native read may delay exit.

The overall architecture and core pipeline are in
[ARCHITECTURE.md](ARCHITECTURE.md).

## 8. Development and testing

```bash
python -m pip install -e ".[dev,ui]"
PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m pytest tests/test_ui_tasks.py tests/test_ui_widgets.py tests/test_ui_main_window.py tests/test_ui_feedback.py -q
```

Offscreen launch and save a main-window screenshot:

```bash
QT_QPA_PLATFORM=offscreen python -m uniconvert.ui.app --smoke-seconds 0 --screenshot /tmp/ui.png
```

Related test layers:

- `test_ui_tasks.py`: queue state machine, progress/ETA, heartbeat,
  cancellation, retry, persistent logging (core stubbed out).
- `test_ui_widgets.py`: presentation behavior of the drop area, table model, and
  delegate.
- `test_ui_main_window.py`: main window assembly, control wiring, result
  open/reveal, and entry-point offscreen smoke test.
- `test_ui_feedback.py`: snapshot collection, redaction, manifest, atomic
  packaging, and dialog offscreen behavior.

## 9. Boundaries and non-goals

- The interface does no spectral deconvolution, peak detection, or
  qualitative/quantitative analytical-layer processing.
- The interface connects to no online service; samples, outputs, logs, and
  diagnostic packages stay on the local machine.
- The interface bundles no vendor DLL, SDK, or executable; optional backends are
  lazily imported per the core rules.
- The status of packaged artifacts (`.app` / `.dmg` / `.exe` / `.AppImage`) is
  in [PLATFORMS.md](PLATFORMS.md); release and packaging boundaries are in
  [RELEASE.md](RELEASE.md).
