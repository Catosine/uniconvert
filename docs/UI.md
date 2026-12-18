# Desktop interface (UI) guide

This guide covers the UniConvert desktop interface, both for non-technical
users and for engineers who need to launch, extend, or troubleshoot it. The
interface only stages samples, collects options, queues tasks, displays
status, and packages local diagnostics; decoding and conversion remain the
responsibility of the core package. The interface does not reimplement any
reader or writer logic.

> All conversion happens locally on the machine: the interface starts no
> background service, embeds no browser component, and never uploads samples or
> outputs. The feedback diagnostic package is likewise generated only as a
> local ZIP; whether to send it, and to whom, is decided manually by the user.

## 1. Install and launch

### Prerequisites

- Python 3.10 or newer.
- The interface components are optional: the core package can be installed
  without PySide6; install the `ui` extra when the desktop interface is
  needed.

```bash
# inside a source checkout
python -m pip install '.[ui]'
```

If launched without the interface dependencies installed, the program shows
an explicit install hint instead of an obscure missing-module traceback:

```text
UniConvert's interface requires PySide6 Essentials, which is not installed.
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
./packaging/linux/run.sh                  # desktop interface
./packaging/linux/run.sh --cli formats    # explicit command-line entry
```

Headless check without a desktop session:

```bash
QT_QPA_PLATFORM=offscreen python -m uniconvert.ui.app --smoke-seconds 0
```

## 2. Typical workflow

1. **Add samples (staging, not yet queued)**: drag an acquisition file or the
   whole `.D` directory into the drop area, or use "Add files" / "Choose
   directory". Samples enter the pending input list; no conversion task is
   created yet, and no format is bound at this point.
2. **Choose the output root**: pick a folder under "Output root directory".
   If left empty, outputs resolve next to the first input's parent directory
   and that directory is written back into the field; they are never dumped
   into the process working directory.
3. **Select output formats (multi-select)**: check one or more format chips
   (see section 3). "Select all" checks all seven formats; "mzML only"
   returns to a single selection. Starting is blocked when no format is
   selected.
4. **Adjust options**: read options, format-specific options, and the
   overwrite toggle (see section 4).
5. **Start conversion**: click "Start". Only at this point are the pending
   samples expanded into independent subtasks as *pending sample × selected
   format*, then enqueued and scheduled by the concurrency setting. The
   concurrency value is locked once the pool has started.
6. **View progress**: the queue list shows each subtask's status, stage,
   progress, speed, elapsed time, and ETA; the top summary counts
   queued / running / succeeded / failed / skipped.
7. **Open results**: select a succeeded task; "Open result" opens it with
   the system default application, "Reveal result" selects the file in the
   file manager.
8. **Handle failures and batches**: a failed or cancelled selected subtask
   can be retried individually ("Retry" re-queues it with its original
   options). The batch toolbar acts on the selected subtask's batch (falling
   back to the first batch): "Cancel batch" cancels every subtask in the
   batch while it is queued or running; "Retry failed" re-queues only the
   failed/cancelled retryable subtasks in the batch; "Remove batch" drops the
   whole batch once it has settled, and refuses while any subtask still runs
   (cancel the batch first). "Clear completed" removes succeeded / cancelled /
   skipped entries; failed entries are kept for explicit review.
9. **Feedback and diagnostics**: click "Feedback" in the top-right to
   generate a local diagnostic ZIP (see section 7).

### Subtask status

| Status | Meaning |
| --- | --- |
| Queued | Enqueued, waiting to be scheduled |
| Reading | Acquisition opened, metadata read |
| Converting | Streaming read and write |
| Writing | Outputs persisted; finalizing validation/location |
| Succeeded | Output committed to the target path |
| Failed | Conversion did not complete; error category and message shown in the detail/diagnosis area |
| Cancelled | User requested cancellation, or cooperative exit on close |
| Skipped | Conflict precheck hit (target exists without overwrite); the subtask is never submitted to a worker thread |

### Batch summary status

Each *sample × format* group forms one batch; its status is derived from the
member subtasks:

| Batch status | Meaning |
| --- | --- |
| Empty / queued / running | Not started, waiting, or still has subtasks in flight |
| Succeeded | All subtasks succeeded |
| Partial | At least one subtask succeeded and at least one failed, cancelled, or skipped; **never reported as succeeded** |
| Failed / cancelled / skipped | No succeeded subtask, classified accordingly |

The batch toolbar appears once at least one batch exists. Its summary shows
the subtask count, selected formats, and succeeded/failed counts; a batch
with a mixed result is labeled **partial**. Batch actions are scoped to that
summary: cancel is enabled while the batch is queued or running, retry-failed
is enabled when it has failed or cancelled subtasks, and remove is enabled
only after the batch has settled.

The progress denominator is used only when the reader reports a trustworthy
scan count. MS1/MS2 subsets and ABF channels that cannot be aligned to scan
counts show a pending progress state; **no percentage is fabricated**. An ETA
is likewise given only when the total count is trustworthy. A prolonged
absence of heartbeats marks the task as "unresponsive", but the program does
not automatically kill slow tasks.

## 3. Inputs and formats

The interface format list matches the core writer registry; all seven can
be selected together:

| Format id | Description |
| --- | --- |
| `mzml` | mzML spectra — standard mass-spectrum exchange format |
| `ms1` | MS1 peak table — MS1 spectra only |
| `ms2` | MS2 peak table — MS2 and above spectra only |
| `mgf` | MGF peak list — peak-list text |
| `msp` | MSP library — spectrum-library text |
| `csv` | CSV peak table — tabular text |
| `abf` | ABF1 chromatographic channels — lossy chromatographic channel export; does not store mass spectra |

Supported container layouts, decoded fields, and scientific boundaries on
the input side are in [FORMAT_SUPPORT.md](FORMAT_SUPPORT.md); ABF1
quantization, grid, and resampling limits are in [ABF.md](ABF.md).

### Output layout and naming

The default `by_format` layout writes each format into its own subdirectory:

```
<output root>/<format directory>/<stem><lowercase suffix>
```

- Format directories use canonical display case: `mzML`, `MS1`, `MS2`,
  `MGF`, `MSP`, `CSV`, `ABF`.
- File suffixes are always lowercase: `.mzml` `.ms1` `.ms2` `.mgf` `.msp`
  `.csv` `.abf`.
- Within a batch, distinct inputs that share a file stem are disambiguated in
  selection order as `<stem>__2`, `<stem>__3`; a stem that already carries an
  `__n` suffix is stripped before renumbering, so two inputs never resolve to
  the same target path.
- Identical inputs (compared by resolved, casefolded path) are deduplicated
  and are not enqueued twice.

### Conflict precheck (existing files are not touched)

- When the target file (and, for ABF, its `.json` sidecar) already exists and
  **overwrite is not checked**, the subtask is marked as a conflict at
  enqueue time: status `skipped`, error category `exists`, `conflict=True`.
  It is **never submitted to a worker thread**, and no existing file is
  written, overwritten, or deleted.
- Before starting, if conflicts exist without overwrite checked, the window
  lists the conflicting targets and asks for confirmation; choosing "No"
  does not start the batch.
- With "Overwrite existing output files" checked, the overwrite flag is
  passed to the writer options; without it, the flag is removed.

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

- **Sample rate (Hz)**: 0 is the default; a value greater than 0 requests
  the given rate.
- **Allow linear resampling (lossy)**: linear interpolation is performed
  only when explicitly checked.
- **Uniform point count**: 0 is the default; a value greater than 0 specifies
  the target point count.

ABF1 is a lossy chromatographic channel export; quantization, resampling,
and grid compatibility follow [ABF.md](ABF.md).

### General options

- **Overwrite existing output files**: when unchecked, an existing target
  goes through the conflict precheck (see section 3) and is not silently
  overwritten.

## 5. Reader isolation

- Each subtask runs in its own worker thread; reader options are deep-copied
  per snapshot, and **reader objects are never shared across subtasks**.
- The metadata precheck opens a read-only metadata reader in its own
  context, reads the scan count, and closes it; the core `convert` call then
  opens its own reader for the actual export. A precheck failure (missing
  backend, unrecognized container, etc.) only leaves the progress denominator
  unknown; the authoritative error is still raised by the core conversion
  call.

## 6. Local logs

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

## 7. Feedback diagnostic package

Feedback is always packaged locally and is not uploaded automatically.
Click "Feedback" to open the diagnostics window, where you can fill in the
issue category, description, and reproduction steps, preview the manifest
and entry sizes, then choose a local path to export the ZIP.

### ZIP entries (fixed manifest; only these are written)

| Entry | Content |
| --- | --- |
| `feedback.txt` | Category, feedback description, reproduction steps (redacted) |
| `metadata.json` | App version, short commit hash (hash only, no repository path), Python/platform summary, task status summary, redaction flags, warnings |
| `tasks.json` | Anonymized snapshot of queued subtasks (status, counts, stage, error category, etc.) |
| `batches.json` | Batch summary snapshot (batch status, succeeded/failed/cancelled/skipped counts, formats, output directory); written only when the manager provides batch summaries |
| `ui_state.json` | A small UI state summary (selected formats, concurrency, filter, pending count, etc.), redacted |
| `recent.log` | Tail of the runtime log (optional, capped at 256 KiB, redacted) |
| `screenshot.png` | Window screenshot (optional); if capture fails, degrades to plain text and records this in the manifest |
| `MANIFEST.json` | Name, size, inclusion status, and notes for each entry |

### Security boundary

- The package **does not** contain raw acquisition samples, converted
  outputs, ABF sidecars, or the source tree. In the dialog, "exclude raw
  acquisition data" and "exclude converted outputs" are locked checkboxes,
  always excluded and cannot be turned off.
- The description is required, up to 8000 characters. Writing uses a staging
  area plus atomic replacement (`os.replace` + `fsync`); a failure cleans up
  the temporary file and leaves no half-written package, and an existing
  diagnostic package is never overwritten (a unique filename is resolved).
- Concurrent exports hold independent snapshots; no mutable buffer is
  shared.

### Redaction

Redaction is on by default:

- Local absolute paths are replaced with placeholders; sample/directory
  basenames are replaced with anonymous IDs; token/credential/password-like
  key values in option values and messages are masked; the password in URL
  userinfo (`user:pass@host`) is masked.
- The screenshot is taken through the window's redacted-grab hook: paths and
  sample names are substituted before the grab, free-form summary/detail
  text is replaced wholesale by a redaction notice, and the original display
  is restored after the grab. The sample and output columns are likewise
  replaced with anonymous IDs and placeholders before capture.
- Text entries (description, log, snapshots) go through the backend
  redaction rules. Review the preview manifest manually before export.

## 8. Interface architecture and threading model

Interface code lives in `src/uniconvert/ui/`, layered as follows:

| Module | Responsibility | Qt-dependent? |
| --- | --- | --- |
| `app.py` | App entry, argument parsing, QApplication and theme assembly; shows an install hint when UI dependencies are missing | Runtime dependency |
| `main_window.py` | Main window, settings controls, native dialogs, pending input list, signal bridging, wiring to the task manager | Yes |
| `widgets.py` | Drop area, format multi-select chips, queue list model and role data | Yes |
| `tasks.py` | Qt-independent task/batch queue, state machine, thread pool, heartbeat monitor, rate/ETA, output naming and conflict precheck, persistent logging | No |
| `worker.py` | Conversion adapter to the core: metadata precheck, progress/stage callbacks, cooperative cancellation, error categorization, local open/reveal helpers | No |
| `feedback.py` | Qt-independent diagnostic snapshot collection, redaction, manifest, and atomic packaging | No |
| `feedback_dialog.py` | Feedback dialog: category, description, options, manifest preview, save selection | Yes |
| `theme.py` | Colors, fonts, corner radius, and global QSS tokens | Binding deferred to `apply_theme` |

Threads and events:

- Conversion runs in `ThreadPoolExecutor` worker threads; the heartbeat
  monitor is a separate daemon thread.
- Worker/monitor threads only produce immutable task snapshots, delivered to
  the main thread through Qt Signal to refresh the UI; exceptions in
  callbacks are isolated and do not terminate the worker thread.
- Cancellation is cooperative: queued tasks are marked cancelled immediately;
  running tasks carry a cancellation event that the core polls at spectrum
  boundaries, before/after ABF materialization, and before output commit.
  In-flight native decode blocks cannot be force-killed; they are released
  only at the next Python boundary.
- Batch actions are wired to the batch toolbar: `cancel_batch` cancels every
  subtask in the selected batch; `retry_failed` re-queues only the retryable
  failed/cancelled subtasks in that batch; `remove_batch` drops the whole
  settled batch record and its subtask entries, and refuses while any subtask
  still runs. Individual subtask cancel/retry/remove remain available on the
  selected subtask. "Clear completed" drops succeeded/cancelled/skipped
  entries and keeps failed entries for review.
- On window close, the task manager waits a bounded time for running tasks,
  then releases the thread pool; a stuck native read may delay exit.

The overall architecture and core pipeline are in
[ARCHITECTURE.md](ARCHITECTURE.md).

## 9. Development and testing

```bash
python -m pip install -e ".[dev,ui]"
PYTHONPATH=src QT_QPA_PLATFORM=offscreen python -m pytest \
  tests/test_ui_tasks.py tests/test_ui_multiformat_tasks.py \
  tests/test_ui_widgets.py tests/test_ui_v2_batch_studio.py \
  tests/test_ui_main_window.py tests/test_ui_feedback.py \
  tests/test_ui_feedback_v2.py tests/test_ui_conversion_integration.py \
  tests/test_ui_multiformat_integration.py tests/test_ui_theme_contrast.py -q
```

Offscreen launch and save a main-window screenshot:

```bash
QT_QPA_PLATFORM=offscreen python -m uniconvert.ui.app --smoke-seconds 0 \
  --screenshot /tmp/ui.png
```

Related test layers:

- `test_ui_tasks.py`: Qt-independent task layer, state machine, progress/ETA,
  heartbeat, cancellation, retry, persistent logging (core stubbed out).
- `test_ui_multiformat_tasks.py`: multi-format batch backend regression
  coverage: sample × format expansion, naming, conflict precheck, batch
  summary including `partial`.
- `test_ui_widgets.py`: presentation behavior of the drop area, format
  picker, list model, and role data.
- `test_ui_v2_batch_studio.py`: main/slave batch-studio window coverage.
- `test_ui_main_window.py`: main window assembly, control wiring, pending
  list, result open/reveal, redacted grab, and entry-point offscreen smoke.
- `test_ui_feedback.py`: snapshot collection, redaction, manifest, atomic
  packaging, and dialog offscreen behavior.
- `test_ui_feedback_v2.py`: batch-aware feedback diagnostic contract.
- `test_ui_conversion_integration.py`: end-to-end `TaskManager` + real worker
  adapter conversion, failure, and retry.
- `test_ui_multiformat_integration.py`: real multi-format batch through the
  manager and worker adapter.
- `test_ui_theme_contrast.py`: WCAG contrast and QSS hygiene for the theme.

## 10. Boundaries and non-goals

- The interface does no spectral deconvolution, peak detection, or
  qualitative/quantitative analytical-layer processing.
- The interface connects to no online service; samples, outputs, logs, and
  diagnostic packages stay on the local machine.
- The interface bundles no vendor DLL, SDK, or executable; optional backends
  are lazily imported per the core rules.
- Local verification covers **Linux x86_64 offscreen** only; macOS and
  Windows have not been run on real hardware, and no frozen bundle has been
  built or run here. The platform matrix is in
  [PLATFORMS.md](PLATFORMS.md); release and packaging boundaries are in
  [RELEASE.md](RELEASE.md).
- This repository ships no measured speed comparison against MSConvert or any
  other converter; interface speed/ETA reflect only the current task's count
  and wall-clock time and do not establish a performance lead.
