# Hourly validation operations

This worker owns the hourly auditable snapshot path:

- `scripts/hourly_validation.sh` — manual entry point.
- `scripts/write_progress_report.py` — collection, summary, and rendering.
- `tests/test_progress_report.py` — unit tests for parsing, rendering,
  redaction, and the agent-count / scheduling policies.
- `artifacts/progress/.gitignore` — keeps raw run logs out of version control.

## Audit window

Snapshots are collected for the window from task start through
**2026-12-18 09:00 Asia/Shanghai**. Each report records whether the current
time is inside that window and the next suggested hour boundary. The window
end is fixed in `write_progress_report.py` (`WINDOW_END`).

## How to run

Manual invocation, once per hour:

```bash
bash scripts/hourly_validation.sh
```

Optional environment variables:

| Variable    | Default    | Effect                                              |
|-------------|------------|-----------------------------------------------------|
| `PYTHON_BIN`| `python3`  | Interpreter used for pytest and the benchmark pass. |
| `SKIP_BENCH`| `0`        | `1` skips the benchmark pass; it is recorded as blocked, never as an empty success. |

The script is stateless and repeatable: every run writes a fresh timestamped
pair of artifacts and does not depend on previous runs beyond reading the
latest earlier snapshot for a light trend comparison.

## Artifact layout

```
artifacts/progress/
├── progress_YYYYMMDD_HHMMSS.json   # auditable machine-readable snapshot
├── progress_YYYYMMDD_HHMMSS.md     # human briefing rendered from the JSON
├── .gitignore                       # ignores raw/
└── raw/                             # raw command output (git-ignored)
    ├── hourly_run_<ts>.log          # shell-level runner log
    ├── pytest_<ts>.log              # full pytest stdout/stderr
    └── bench_<ts>.json              # raw benchmark JSON (when run)
```

The JSON and Markdown are the on-disk auditable trail. Files under `raw/` are
local scratch: they capture verbose command output for reproduction.

At setup the repository top-level `.gitignore` already lists `artifacts/progress/`
and `logs/`, so this whole tree (briefings included) stays out of version
control; the nested `artifacts/progress/.gitignore` additionally marks `raw/`
as scratch. Briefings are local audit artifacts, not committed history. If
commit-worthy snapshots are later required, the shared `.gitignore` must be
adjusted by its owner — this worker does not edit that file.

## What each snapshot contains

| Section            | Content                                                                 |
|--------------------|-------------------------------------------------------------------------|
| `environment`      | Interpreter, executable, platform, machine, relevant package versions (a missing package is `null`, not `0`). |
| `git`              | Branch, HEAD SHA, dirty flag, capped porcelain entry list.             |
| `pytest`           | Command, exit code, collected/passed/failed/errors/skipped/xfailed/xpassed, duration, capped failure list, raw log path. |
| `fixture_smoke`    | Each checked-in fixture (`amber.D`, `copper.D`, `gold.D`, `orange.D`) opened through the contract reader; spectra, peaks, retention-time presence, per-fixture status and reason. |
| `benchmark`        | One `benchmarks/bench_decode.py` pass; real backends and the provisional synthetic section stay separate. Blocked backends carry a reason; missing numbers stay `null`. |
| `blockers`         | Derived from non-green pytest, fixture, benchmark, scheduler, and agent-count signals, with severity and source. |
| `next_hour_suggestions` | Heuristic actions tied to the blocker they address; green-state suggestion when everything passes. |
| `active_agents`    | See policy below.                                                      |
| `scheduling`       | Scheduler probes and push-channel status; see feasibility below.        |
| `comparison_to_previous` | Passed/failed/errors delta against the latest earlier snapshot.    |

## Active agent count policy

The VM process list **cannot** be mapped reliably to agent identities: agent
runtimes share a host supervisor, and PIDs cannot be attributed to specific
agents. Therefore:

- `active_agents.active_count` is always `null` in an auto-generated snapshot.
- The source is labeled `conversation-layer input required`.
- A workspace directory listing is kept only as an explicitly labeled
  filesystem proxy (`workspace_proxy.directory_count`); stale and finished
  agents still occupy directories, so this count must not be quoted as a live
  active count.
- No number is imputed. In particular, a default such as `20` must not be
  filled in. The orchestrator supplies the live count at conversation layer.

## Scheduling feasibility (observed at setup)

The runner probes the scheduler on every snapshot and records the result; the
conclusion below matches the setup-time observation in this VM.

| Probe                  | Observed state                                                |
|------------------------|---------------------------------------------------------------|
| `cron` binary          | Present (`/usr/sbin/cron`), but **no cron daemon process** is running. |
| User crontab           | None installed.                                               |
| PID 1                  | `dumb-init`, not `systemd`; `systemctl` cannot manage user services here. |
| `at` daemon            | Not installed.                                                |
| Chat push channel      | None configured for this task.                                |

Consequences, stated without overclaim:

- **Unattended hourly automation is not implemented.** There is no background
  daemon, installed schedule, or persistent loop driving this script.
- The briefing is produced only when the script is invoked manually.
- **No report is pushed to any chat group or person automatically.** The
  `scheduling.push_channel` section records `available: false`.
- Installing a cron entry, systemd unit, or any daemon is out of scope for
  this worker and has not been done. If unattended runs are later required, a
  host-level scheduler must be installed and its entries verified; the report
  will then show `persistent_scheduler_detected: true`.

## Exit codes

| Code | Meaning                                                                 |
|------|-------------------------------------------------------------------------|
| `0`  | Report written and all checked signals green (pytest exit 0, every fixture smoke opened). |
| `1`  | Report written, but a checked signal failed (pytest failures/errors or a fixture smoke error). |
| `2`  | Infrastructure failure: the report could not be written at all.         |

A non-zero code is the real subprocess exit status; the runner does not mask
pytest or collector failures behind a successful shell exit.

## Secrets and logs

- The collector never dumps the process environment. Credential-looking
  values (token/secret/password/api-key/authorization assignments, URL
  userinfo, token query parameters) are masked before any reason or log line
  is written.
- Raw logs under `raw/` are git-ignored; only redacted summaries enter the
  committed JSON/Markdown.

## Verification

Run the focused tests:

```bash
PYTHONPATH=src python3 -m pytest tests/test_progress_report.py -q
```

Produce one snapshot and inspect the briefing:

```bash
bash scripts/hourly_validation.sh
# then open artifacts/progress/progress_*.md and progress_*.json
```

Checks a reviewer should run:

1. The JSON parses and every required section is present.
2. `active_agents.active_count` is `null` and labeled conversation-layer.
3. The scheduling section matches the actual probe results; no unattended
   loop or chat push is claimed.
4. A failing pytest or fixture smoke yields exit code `1`, not `0`.
5. `raw/` entries are ignored by git (the repository `.gitignore` currently
   ignores the whole `artifacts/progress/` tree).

## Boundaries

- This worker does not edit shared source, other workers' files, or
  `.research/` material.
- Benchmark synthetic numbers measure harness plumbing only and are flagged
  `provisional`; they are never quoted as vendor-file throughput.
- Optional backend dependencies that cannot be imported are recorded as
  `blocked` with a reason; they are not timed against an imputed baseline.
