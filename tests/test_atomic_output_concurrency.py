"""Concurrency regression for atomic output staging (D4).

The atomic writers used to name their staged siblings after ``os.getpid()``
alone. Two callers in the same process (threads) targeting the same directory
could then pick the same temporary name, and a PID reuse across processes
could clash. These tests pin the replacement behavior:

* staged siblings are unique within the directory even for repeated calls in
  the same PID;
* concurrent ABF exports to the same target leave no temporary leftovers and
  promote a valid main file plus paired sidecar;
* concurrent ``convert`` promotions to the same target clean their partial
  stages, with no leftover ``.partial`` file.

No optional backend or checked-in fixture is required; synthetic channels and
in-memory fakes are used. Run from the repo root::

    pytest tests/test_atomic_output_concurrency.py
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import struct
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
from pathlib import Path
from typing import Any, Iterator

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from uniconvert.base import RawReader  # noqa: E402
from uniconvert.models import Chromatogram, RunMetadata, Spectrum  # noqa: E402
from uniconvert import registry  # noqa: E402
from uniconvert.writers import abf as abf_writer  # noqa: E402

convert_mod = import_module("uniconvert.convert")

_WORKERS = 12
_STAGED_CALLS = 30
_PROCESS_WORKERS = 8
_PAYLOAD_SIZE = 64


def _strict_channel(seed: int = 0) -> Any:
    times = np.arange(120, dtype=np.float64) * 0.01
    rng = np.random.default_rng(seed)
    intensities = 100.0 * np.sin(2 * np.pi * 3 * times) + rng.normal(
        0, 1.0, times.size
    )
    from uniconvert.models import Chromatogram

    return Chromatogram(
        id="TIC", times=times, intensities=intensities, kind="TIC", metadata={}
    )


def _leftover_stagers(directory: Path) -> list[Path]:
    # Retained advisory lock siblings (``.*.lock``) are intentional stable
    # files, not staged residue.
    return [
        path
        for path in directory.glob(".*")
        if path.name != "."
        and (".tmp." in path.name or path.name.endswith(".partial"))
    ]


# --------------------------------------------------------------------------- #
# Staged sibling uniqueness within one process
# --------------------------------------------------------------------------- #


def test_staged_sibling_names_are_unique_in_same_pid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destination = tmp_path / "output.abf"
    pid = str(os.getpid())
    real_mkstemp = tempfile.mkstemp
    sequence = 0

    def pid_containing_mkstemp(*args: Any, **kwargs: Any) -> tuple[int, str]:
        """Force the random component to contain PID digits as a substring."""
        nonlocal sequence
        fd, original_name = real_mkstemp(*args, **kwargs)
        original = Path(original_name)
        prefix = str(kwargs.get("prefix", ""))
        suffix = str(kwargs.get("suffix", ""))
        sequence += 1
        renamed = original.with_name(
            f"{prefix}random{sequence}-pid-{pid}{suffix}"
        )
        os.rename(original, renamed)
        return fd, str(renamed)

    monkeypatch.setattr(tempfile, "mkstemp", pid_containing_mkstemp)

    def unexpected_getpid() -> int:
        raise AssertionError("staged naming must not derive from the process ID")

    # A random suffix may legitimately contain the PID's decimal digits. Ban
    # PID lookups in the implementation modules without disabling tempfile's
    # own fork-safe random-name reseeding.
    class OsWithoutGetPid:
        def __getattr__(self, attribute: str) -> Any:
            return getattr(os, attribute)

        def getpid(self) -> int:
            return unexpected_getpid()

    monkeypatch.setattr(abf_writer, "os", OsWithoutGetPid())
    monkeypatch.setattr(convert_mod, "os", OsWithoutGetPid())

    abf_names = {
        abf_writer._staged_sibling(destination, "tmp").name
        for _ in range(_STAGED_CALLS)
    }
    convert_names = {
        convert_mod._staged_sibling(destination, ".partial").name
        for _ in range(_STAGED_CALLS)
    }

    assert len(abf_names) == _STAGED_CALLS
    assert len(convert_names) == _STAGED_CALLS
    assert abf_names.isdisjoint(convert_names)

    for name in abf_names | convert_names:
        assert name.startswith(".")
        assert pid in name, "controlled random name must exercise PID-like digits"
        staged = tmp_path / name
        assert staged.parent == tmp_path, "staged file stays a same-directory sibling"
    # ABF helpers leave their empty placeholder behind; the convert helper
    # removes its placeholder, so only clean up what exists.
    for staged in tmp_path.iterdir():
        if staged.name in abf_names:
            staged.unlink()


# --------------------------------------------------------------------------- #
# Concurrent ABF export to one target
# --------------------------------------------------------------------------- #


def test_concurrent_abf_same_target_single_winner(tmp_path: Path) -> None:
    """Concurrent ABF exporters: one winner, the rest refused FileExistsError."""
    out = tmp_path / "concurrent.abf"
    sidecar = Path(str(out) + ".json")
    channel = _strict_channel()
    outcomes: list[str] = []
    lock = threading.Lock()

    def _export(_: int) -> None:
        try:
            abf_writer.write_abf([channel], out)
            status = "ok"
        except FileExistsError:
            status = "exists"
        except Exception as exc:  # Record unexpected errors instead of masking them.
            status = f"error:{exc!r}"
        with lock:
            outcomes.append(status)

    with ThreadPoolExecutor(max_workers=_WORKERS) as pool:
        list(pool.map(_export, range(_WORKERS)))

    assert out.is_file(), "the sole winner must leave a final ABF"
    assert out.read_bytes()[:4] == b"ABF ", "promoted main file is a valid ABF1"
    assert sidecar.is_file(), "paired sidecar must exist beside the final ABF"
    report = json.loads(sidecar.read_text(encoding="utf-8"))
    assert report["sidecar"] == sidecar.name
    winners = [status for status in outcomes if status == "ok"]
    assert len(winners) == 1, f"expected one winner, outcomes={outcomes}"
    assert all(status == "exists" for status in outcomes if status != "ok"), outcomes
    assert _leftover_stagers(tmp_path) == [], "no temporary sibling may survive"


# --------------------------------------------------------------------------- #
# Concurrent convert() promotion to one target
# --------------------------------------------------------------------------- #


class _FakeReader(RawReader):
    def __init__(self, source: Any, **options: Any) -> None:
        self.source = Path(source)
        self.closed = False

    @property
    def metadata(self) -> RunMetadata:
        return RunMetadata(
            source=self.source,
            format_name="fake",
            instrument=None,
            acquisition_time=None,
            scan_count=2,
            extra={},
        )

    def iter_spectra(self) -> Iterator[Spectrum]:
        yield Spectrum(
            scan_id="0", index=0, retention_time=1.0,
            mz_array=[100.0, 200.0], intensity_array=[10.0, 20.0],
        )
        yield Spectrum(
            scan_id="1", index=1, retention_time=2.0,
            mz_array=[100.0, 200.0], intensity_array=[10.0, 20.0],
        )

    def iter_chromatograms(self) -> Iterator[Any]:
        return iter(())

    def close(self) -> None:
        self.closed = True


def _fake_writer(items: Any, output: Any, **options: Any) -> int:
    Path(output).write_bytes(b"concurrent-payload")
    return len(list(items))


def test_concurrent_convert_same_target_cleans_partials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destination = tmp_path / "concurrent.mzml"
    readers: list[_FakeReader] = []

    def _reader_factory(path: Any, **kw: Any) -> _FakeReader:
        reader = _FakeReader(path, **kw)
        readers.append(reader)
        return reader

    monkeypatch.setattr(registry, "open_raw", _reader_factory)
    monkeypatch.setattr(convert_mod, "_load_writer", lambda module, fn: _fake_writer)

    def _convert(_: int) -> None:
        convert_mod.convert(
            "fake.d", destination, output_format="mzml",
            writer_options={"overwrite": True},
        )

    with ThreadPoolExecutor(max_workers=_WORKERS) as pool:
        list(pool.map(_convert, range(_WORKERS)))

    assert destination.is_file()
    assert destination.read_bytes() == b"concurrent-payload"
    assert all(reader.closed for reader in readers), "every reader must be released"
    assert _leftover_stagers(tmp_path) == [], "no partial stage may survive"


# --------------------------------------------------------------------------- #
# Multi-process pressure: one complete payload, paired main + sidecar
# --------------------------------------------------------------------------- #


def _mp_payload(tag: str) -> bytes:
    return b"RUN-" + tag.encode("ascii").ljust(_PAYLOAD_SIZE - 4, b"x")


def _mp_convert_worker(tag: str, destination: str, queue: mp.Queue) -> None:
    """Child: install fakes in-process, then convert to the shared target."""
    from importlib import import_module

    reg = import_module("uniconvert.registry")
    cmod = import_module("uniconvert.convert")

    class LocalReader(RawReader):
        def __init__(self, source: Any, **options: Any) -> None:
            self.source = Path(source)
            self.closed = False
            self.opened = False

        @property
        def metadata(self) -> RunMetadata:
            return RunMetadata(
                source=self.source, format_name="fake", instrument=None,
                acquisition_time=None, scan_count=2, extra={},
            )

        def iter_spectra(self) -> Iterator[Spectrum]:
            yield Spectrum(
                scan_id="0", index=0, retention_time=1.0,
                mz_array=[100.0, 200.0], intensity_array=[10.0, 20.0],
            )

        def iter_chromatograms(self) -> Iterator[Any]:
            return iter(())

        def close(self) -> None:
            self.closed = True

    reader = LocalReader("fake.d")

    def _factory(path: Any, **kw: Any) -> LocalReader:
        reader.opened = True  # type: ignore[attr-defined]
        return reader

    reg.open_raw = _factory
    payload = _mp_payload(tag)

    def local_writer(items: Any, output: Any, **options: Any) -> int:
        list(items)
        Path(output).write_bytes(payload)
        return 2

    cmod._load_writer = lambda module, fn: local_writer
    try:
        cmod.convert("fake.d", destination, output_format="mzml")
        queue.put({"status": "ok", "opened": reader.opened, "closed": reader.closed})
    except FileExistsError:
        queue.put({"status": "exists", "opened": reader.opened, "closed": reader.closed})
    except Exception as exc:  # report, do not mask
        queue.put({
            "status": "error", "opened": reader.opened,
            "closed": reader.closed, "exc": repr(exc),
        })


def test_multiprocess_convert_one_complete_payload(tmp_path: Path) -> None:
    """N processes race to one destination; the winner's payload is intact."""
    destination = tmp_path / "run.mzml"
    queue: mp.Queue = mp.Queue()
    tags = [f"P{i}" for i in range(_PROCESS_WORKERS)]
    payloads = {_mp_payload(tag) for tag in tags}

    procs = [
        mp.Process(target=_mp_convert_worker, args=(tag, str(destination), queue))
        for tag in tags
    ]
    for proc in procs:
        proc.start()
    for proc in procs:
        proc.join(timeout=120)

    outcomes = [queue.get() for _ in procs]
    assert destination.exists(), "at least one process must promote an output"
    final = destination.read_bytes()
    assert final in payloads, f"torn or foreign payload: {final!r}"
    assert all(
        not item["opened"] or item["closed"] for item in outcomes
    ), "every opened child reader must close"
    others = [item for item in outcomes if item["status"] not in ("ok", "exists")]
    assert not others, f"unexpected child failures: {others}"
    assert _leftover_stagers(tmp_path) == [], "no partial stage may survive"


def _mp_abf_worker(run: int, out: str, queue: mp.Queue) -> None:
    """Child: write a distinct-channel ABF to the shared target."""
    times = np.arange(120, dtype=np.float64) * 0.01
    rng = np.random.default_rng(run)
    intensities = 100.0 * np.sin(2 * np.pi * 3 * times) + rng.normal(
        0, 1.0, times.size
    )
    channel = Chromatogram(
        id=f"R{run:02d}", times=times, intensities=intensities,
        kind="TIC", metadata={},
    )
    try:
        abf_writer.write_abf([channel], out)
        queue.put({"run": run, "status": "ok"})
    except FileExistsError:
        queue.put({"run": run, "status": "exists"})
    except Exception as exc:
        queue.put({"run": run, "status": "error", "exc": repr(exc)})


def test_multiprocess_abf_paired_main_matches_sidecar(tmp_path: Path) -> None:
    """Concurrent ABF exports: one winner; main header and sidecar share a run."""
    out = tmp_path / "run.abf"
    sidecar = Path(str(out) + ".json")
    queue: mp.Queue = mp.Queue()

    procs = [
        mp.Process(target=_mp_abf_worker, args=(i, str(out), queue))
        for i in range(_PROCESS_WORKERS)
    ]
    for proc in procs:
        proc.start()
    for proc in procs:
        proc.join(timeout=120)

    outcomes = [queue.get() for _ in procs]
    assert out.exists(), "the sole winner must leave a final ABF"
    assert sidecar.exists(), "paired sidecar must exist beside the final ABF"
    data = out.read_bytes()
    assert data[:4] == b"ABF "
    header_name = struct.unpack_from(
        "<10s", data, abf_writer._OFF_CHANNEL_NAME
    )[0].decode("ascii", errors="replace").strip()
    report = json.loads(sidecar.read_text(encoding="utf-8"))
    side_id = str(report["channels"][0]["id"]).strip()
    assert header_name == side_id, (
        f"cross-run pair mismatch: main={header_name!r} sidecar={side_id!r}"
    )
    winners = [item for item in outcomes if item["status"] == "ok"]
    assert len(winners) == 1, f"expected one winner, outcomes={outcomes}"
    assert all(
        item["status"] == "exists" for item in outcomes if item["status"] != "ok"
    ), outcomes
    assert _leftover_stagers(tmp_path) == [], "no staged sibling or lock may survive"


# --------------------------------------------------------------------------- #
# Same-directory lock: POSIX flock, stable retained file, kernel release
# --------------------------------------------------------------------------- #

_LOCK_SUITES = [
    (
        "promote",
        convert_mod,
        "_acquire_promote_lock",
        "_release_promote_lock",
        "_PROMOTE_LOCK_TIMEOUT_SECONDS",
    ),
    (
        "pair",
        abf_writer,
        "_acquire_pair_lock",
        "_release_pair_lock",
        "_PAIR_LOCK_TIMEOUT_SECONDS",
    ),
]


def _lock_suite(name: str) -> tuple[Any, Any, Any, str]:
    for suite_name, module, acquire, release, timeout in _LOCK_SUITES:
        if suite_name == name:
            return module, getattr(module, acquire), getattr(module, release), timeout
    raise KeyError(name)


@pytest.mark.parametrize("suite_name", [s[0] for s in _LOCK_SUITES])
def test_lock_file_is_retained_and_reusable_after_release(
    tmp_path: Path, suite_name: str
) -> None:
    _module, acquire, release, _ = _lock_suite(suite_name)
    lock_path = tmp_path / ".target.lock"

    handle_a = acquire(lock_path)
    release(handle_a)
    assert lock_path.exists(), "stable lock file is retained after release"

    handle_b = acquire(lock_path)  # reuses the same stable file
    try:
        assert handle_b[0] == lock_path
    finally:
        release(handle_b)
    assert lock_path.exists()


@pytest.mark.parametrize("suite_name", [s[0] for s in _LOCK_SUITES])
def test_active_lock_blocks_a_second_holder(
    tmp_path: Path, suite_name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    module, acquire, release, timeout_attr = _lock_suite(suite_name)
    monkeypatch.setattr(module, timeout_attr, 0.05)
    lock_path = tmp_path / ".target.lock"

    holder = acquire(lock_path)
    try:
        with pytest.raises(TimeoutError):
            acquire(lock_path)
    finally:
        release(holder)

    # Once the first holder releases, the next holder acquires cleanly.
    retry = acquire(lock_path)
    release(retry)


@pytest.mark.parametrize("suite_name", [s[0] for s in _LOCK_SUITES])
def test_non_retryable_flock_errno_propagates(
    tmp_path: Path, suite_name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import errno as _errno

    module, acquire, _release, _ = _lock_suite(suite_name)
    lock_path = tmp_path / ".target.lock"

    def _bad_flock(_fd: int, _flag: int) -> None:
        raise OSError(_errno.EBADF, "bad file descriptor")

    monkeypatch.setattr(module.fcntl, "flock", _bad_flock)
    with pytest.raises(OSError) as exc_info:
        acquire(lock_path)
    assert exc_info.value.errno == _errno.EBADF


@pytest.mark.parametrize("suite_name", [s[0] for s in _LOCK_SUITES])
def test_release_never_unlocks_by_deleting_the_lock_file(
    tmp_path: Path, suite_name: str
) -> None:
    """Interleaving regression: release must not unlink a new holder's file.

    The older token/stale design could unlink a lock recreated between the
    holder's read and release. The flock design never unlinks the lock file at
    all; simulate the file being replaced after acquisition and confirm the
    release leaves it on disk.
    """
    _module, acquire, release, _ = _lock_suite(suite_name)
    lock_path = tmp_path / ".target.lock"

    handle = acquire(lock_path)
    lock_path.write_text("replaced-by-another-holder", encoding="ascii")
    release(handle)

    assert lock_path.exists(), "release must never delete the lock sibling"


def test_threads_serialize_on_the_same_lock(tmp_path: Path) -> None:
    _module, acquire, release, _ = _lock_suite("promote")
    lock_path = tmp_path / ".target.lock"
    counter = 0
    active = 0
    max_active = 0
    state = threading.Lock()

    def worker(_: int) -> None:
        nonlocal counter, active, max_active
        handle = acquire(lock_path)
        try:
            with state:
                active += 1
                max_active = max(max_active, active)
            time.sleep(0.005)
            with state:
                active -= 1
                counter += 1
        finally:
            release(handle)

    with ThreadPoolExecutor(max_workers=_WORKERS) as pool:
        list(pool.map(worker, range(_WORKERS)))

    assert counter == _WORKERS
    assert max_active == 1, "lock must exclude concurrent holders"
    assert lock_path.exists()


def test_lock_released_after_exception(tmp_path: Path) -> None:
    _module, acquire, release, _ = _lock_suite("pair")
    lock_path = tmp_path / ".target.lock"
    handle = acquire(lock_path)
    try:
        raise RuntimeError("simulated mid-critical-section failure")
    except RuntimeError:
        release(handle)
    # The lock is released (next caller acquires) while the file is retained.
    retry = acquire(lock_path)
    release(retry)
    assert lock_path.exists()
