"""Independent red-team: atomic output staging, same-target collision and cleanup.

This suite probes the ``agilent_raw.convert`` output pipeline for the
atomicity / cleanup invariants required before a public release:

* the staged file is a sibling of the destination (same directory) so the
  final ``os.replace`` stays on one filesystem;
* a successful conversion promotes the staged file and leaves no
  ``.partial`` stage behind;
* a writer / pipeline failure removes its own partial stage, rolls back an
  ABF sidecar, and leaves any pre-existing destination untouched;
* concurrent callers (threads and processes) writing the *same* destination
  must not leave a torn, interleaved or empty destination, and must not leak
  partial stages;
* a destination that already exists is not replaced without ``overwrite=True``.

Readers and writers are in-memory fakes installed through the same seams used
by :mod:`tests.test_convert_error_contract` (``registry.open_raw`` and the
converter module's ``_load_writer``). No optional backend, checked-in binary
fixture or vendor executable is required.

Defects found here are routed to the convert / writer owner; this file does
not modify ``src/``. Per red-team protocol, failing contract tests are left as
ordinary assertions (no ``xfail``, no deletion) until the implementation
lands; the current baseline pass/fail per case is recorded in
``docs/ATOMIC_OUTPUT_REDTEAM.md``.
"""
from __future__ import annotations

import errno
import fcntl
import inspect
import multiprocessing as mp
import os
import sys
import threading
import time
from importlib import import_module
from pathlib import Path
from typing import Any, Iterator

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from agilent_raw.base import RawReader  # noqa: E402
from agilent_raw.models import Chromatogram, RunMetadata, Spectrum  # noqa: E402
from agilent_raw import registry  # noqa: E402

convert_mod = import_module("agilent_raw.convert")
abf_writer = import_module("agilent_raw.writers.abf")

PAYLOAD_PREFIX = b"COMPLETE-"


def _spec(index: int) -> Spectrum:
    return Spectrum(
        scan_id=str(index),
        index=index,
        retention_time=1.0 + index,
        mz_array=[100.0, 200.0],
        intensity_array=[10.0, 20.0],
    )


class _FakeReader(RawReader):
    """Minimal reader double recording close and consumption."""

    def __init__(self, source: Any, **options: Any) -> None:
        self.source = Path(source)
        self.options = options
        self.closed = False
        self.spectra_consumed = False
        self.chroms: list[Chromatogram] = []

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
        self.spectra_consumed = True
        yield _spec(0)
        yield _spec(1)

    def iter_chromatograms(self) -> Iterator[Chromatogram]:
        return iter(self.chroms)

    def close(self) -> None:
        self.closed = True


def _install_reader(monkeypatch: pytest.MonkeyPatch, reader: _FakeReader) -> None:
    monkeypatch.setattr(registry, "open_raw", lambda path, **kw: reader)


def _install_writer(monkeypatch: pytest.MonkeyPatch, writer: Any) -> None:
    monkeypatch.setattr(convert_mod, "_load_writer", lambda module, fn: writer)


def _marker(tag: str) -> bytes:
    return PAYLOAD_PREFIX + tag.encode()


def _recording_writer(tag: str, staged: dict[str, Path] | None = None) -> Any:
    """Writer that lands a complete, tag-marked payload on the staged path."""

    def writer(items: Any, output: Any, **options: Any) -> int:
        list(items)
        out = Path(output)
        if staged is not None:
            staged["path"] = out
        out.write_bytes(_marker(tag))
        return 2

    return writer


def _partials(directory: Path) -> list[Path]:
    return [p for p in directory.glob(".*.partial") if p.is_file()]


# --------------------------------------------------------------------------- #
# Staging layout and successful promotion
# --------------------------------------------------------------------------- #


def test_staged_file_is_sibling_in_destination_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stage must live next to the destination so replace is one filesystem."""
    reader = _FakeReader("fake.d")
    _install_reader(monkeypatch, reader)
    staged: dict[str, Path] = {}
    destination = tmp_path / "run.mzml"

    _install_writer(monkeypatch, _recording_writer("A", staged))
    convert_mod.convert("fake.d", destination, output_format="mzml")

    stage = staged["path"]
    assert stage.parent == destination.parent
    assert stage.name.startswith(f".{destination.name}.")
    assert stage.name.endswith(".partial")
    assert destination.read_bytes() == _marker("A")
    assert not stage.exists(), "staged file must be gone after promotion"
    assert reader.closed


def test_successful_conversion_leaves_no_partial_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_reader(monkeypatch, _FakeReader("fake.d"))
    _install_writer(monkeypatch, _recording_writer("B"))
    destination = tmp_path / "run.mgf"

    convert_mod.convert("fake.d", destination, output_format="mgf")

    assert destination.exists()
    assert not _partials(tmp_path), f"partial stages leaked: {[p.name for p in _partials(tmp_path)]}"


# --------------------------------------------------------------------------- #
# Failure cleanup: partial removed, pre-existing destination preserved
# --------------------------------------------------------------------------- #


def test_writer_exception_cleans_partial_and_preserves_destination(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reader = _FakeReader("fake.d")
    _install_reader(monkeypatch, reader)
    destination = tmp_path / "run.mzml"
    destination.write_bytes(b"ORIGINAL-USER-BYTES")

    def boom_writer(items: Any, output: Any, **options: Any) -> int:
        list(items)
        Path(output).write_bytes(b"half-written")
        raise RuntimeError("boom mid-write")

    _install_writer(monkeypatch, boom_writer)

    # overwrite=True clears the upfront existence gate so the failure happens
    # inside the writer; on failure the original bytes must still be intact
    # because promotion never ran.
    with pytest.raises(RuntimeError, match="boom"):
        convert_mod.convert(
            "fake.d", destination, output_format="mzml",
            writer_options={"overwrite": True},
        )

    assert destination.read_bytes() == b"ORIGINAL-USER-BYTES"
    assert not _partials(tmp_path)
    assert reader.closed


def test_abf_failure_removes_orphan_sidecar_and_partial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _install_reader(monkeypatch, _FakeReader("fake.d"))
    destination = tmp_path / "trace.abf"
    sidecar = Path(str(destination) + ".json")

    def abf_boom(chromatograms: Any, output: Any, **options: Any) -> int:
        Path(output).write_bytes(b"abf-partial")
        sidecar_option = options.get("sidecar")
        if sidecar_option is not None:
            Path(sidecar_option).write_text('{"lossy": true}')
        raise RuntimeError("abf boom")

    _install_writer(monkeypatch, abf_boom)

    with pytest.raises(RuntimeError, match="abf boom"):
        convert_mod.convert("fake.d", destination, output_format="abf")

    assert not destination.exists()
    assert not sidecar.exists(), "committed sidecar must be rolled back on failure"
    assert not _partials(tmp_path)


# --------------------------------------------------------------------------- #
# Same-target concurrency: threads
# --------------------------------------------------------------------------- #


def _run_threads(count: int, destination: Path) -> list[tuple[str, str, str]]:
    outcomes: list[tuple[str, str, str]] = []
    lock = threading.Lock()
    barrier = threading.Barrier(count)

    def worker(index: int) -> None:
        tag = f"T{index}"
        try:
            barrier.wait()
            convert_mod.convert(
                "fake.d", destination, output_format="mzml",
                writer_options={"overwrite": False},
            )
            status = "ok"
            detail = ""
        except Exception as exc:  # red team: record every outcome, do not mask
            status = "error"
            detail = repr(exc)
        with lock:
            outcomes.append((status, tag, detail))

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return outcomes


def test_concurrent_threads_same_target_leave_complete_output_and_no_partial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Concurrent creators must not produce a torn destination or leak stages."""
    reader = _FakeReader("fake.d")
    _install_reader(monkeypatch, reader)
    destination = tmp_path / "run.mzml"

    # The seam holds one writer; tag it from the thread index via a shared map.
    tags: dict[int, str] = {}

    def shared_writer(items: Any, output: Any, **options: Any) -> int:
        list(items)
        out = Path(output)
        tag = tags.get(threading.get_ident(), "X")
        out.write_bytes(_marker(tag))
        return 2

    _install_writer(monkeypatch, shared_writer)

    outcomes: list[tuple[str, str, str]] = []
    barrier = threading.Barrier(8)
    lock = threading.Lock()

    def worker(index: int) -> None:
        tag = f"T{index}"
        tags[threading.get_ident()] = tag
        try:
            barrier.wait()
            convert_mod.convert("fake.d", destination, output_format="mzml")
            status, detail = "ok", ""
        except Exception as exc:
            status, detail = "error", repr(exc)
        with lock:
            outcomes.append((status, tag, detail))

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert destination.exists(), "at least one creator should promote an output"
    final = destination.read_bytes()
    assert final.startswith(PAYLOAD_PREFIX), f"destination is torn/non-marker: {final!r}"
    assert not _partials(tmp_path), f"partial stages leaked: {[p.name for p in _partials(tmp_path)]}"
    assert reader.closed


def test_preexisting_destination_survives_concurrent_non_overwrite_callers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An existing destination must survive concurrent overwrite=False callers."""
    reader = _FakeReader("fake.d")
    _install_reader(monkeypatch, reader)
    _install_writer(monkeypatch, _recording_writer("LATE"))
    destination = tmp_path / "run.mzml"
    destination.write_bytes(b"ORIGINAL-USER-BYTES")

    outcomes = _run_threads(4, destination)

    assert destination.read_bytes() == b"ORIGINAL-USER-BYTES"
    assert all(status == "error" and "FileExistsError" in detail for status, _, detail in outcomes)
    assert not _partials(tmp_path)


def test_concurrent_creators_do_not_clobber_each_other_without_overwrite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Contract: non-overwrite creators racing to a new path must serialize.

    If two creators both report success, the promoted destination must match
    their payload; a later non-overwrite promotion must not replace a file
    already promoted by another caller. Check-then-act without a promotion lock
    lets the last ``os.replace`` win nondeterministically, so this case exposes
    that gap. This is an ordinary failing assertion while the convert owner
    implements same-destination serialization; it is not ``xfail``-ed.
    """
    reader = _FakeReader("fake.d")
    _install_reader(monkeypatch, reader)
    destination = tmp_path / "run.mzml"
    tags: dict[int, str] = {}
    count = 12
    # Writer-side barrier: every caller stages its own file before any caller
    # returns to promotion. This removes scheduler luck and deterministically
    # exposes the check-then-act promotion gap.
    staged_barrier = threading.Barrier(count, timeout=30)

    def shared_writer(items: Any, output: Any, **options: Any) -> int:
        list(items)
        Path(output).write_bytes(_marker(tags.get(threading.get_ident(), "X")))
        staged_barrier.wait()
        return 2

    _install_writer(monkeypatch, shared_writer)

    outcomes: list[tuple[str, str, str]] = []
    barrier = threading.Barrier(count)
    lock = threading.Lock()

    def worker(index: int) -> None:
        tag = f"C{index}"
        tags[threading.get_ident()] = tag
        try:
            barrier.wait()
            convert_mod.convert("fake.d", destination, output_format="mzml")
            status, detail = "ok", ""
        except Exception as exc:
            status, detail = "error", repr(exc)
        with lock:
            outcomes.append((status, tag, detail))

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    final = destination.read_bytes()
    ok_tags = [tag for status, tag, _ in outcomes if status == "ok"]
    # Either a sole winner promoted, or losers were refused; a promoted file
    # must not be overwritten by a later non-overwrite creator.
    assert len(ok_tags) <= 1, (
        f"{len(ok_tags)} creators succeeded but only one destination exists; "
        f"outcomes={outcomes}; final={final!r}"
    )
    if ok_tags:
        assert final == _marker(ok_tags[0])
    assert not _partials(tmp_path)


# --------------------------------------------------------------------------- #
# Same-target concurrency: processes
# --------------------------------------------------------------------------- #


def _process_worker(tag: str, destination: str, queue: mp.Queue) -> None:
    """Child: install the fakes in-process, then convert to the shared target."""
    from importlib import import_module

    reg = import_module("agilent_raw.registry")
    cmod = import_module("agilent_raw.convert")

    class LocalReader(RawReader):
        @property
        def metadata(self):
            return RunMetadata(
                source=Path("fake.d"), format_name="fake", instrument=None,
                acquisition_time=None, scan_count=2, extra={},
            )

        def iter_spectra(self):
            yield _spec(0)
            yield _spec(1)

        def iter_chromatograms(self):
            return iter(())

        def close(self):
            pass

    reg.open_raw = lambda path, **kw: LocalReader()

    def local_writer(items: Any, output: Any, **options: Any) -> int:
        list(items)
        Path(output).write_bytes(_marker(tag))
        return 2

    cmod._load_writer = lambda module, fn: local_writer

    try:
        cmod.convert("fake.d", destination, output_format="mzml")
        queue.put({"status": "ok", "tag": tag})
    except Exception as exc:  # red team: report, do not mask
        queue.put({"status": "error", "tag": tag, "exc": repr(exc)})


def test_concurrent_processes_same_target_leave_complete_output_and_no_partial(
    tmp_path: Path,
) -> None:
    destination = tmp_path / "run.mzml"
    queue: mp.Queue = mp.Queue()
    count = 8

    processes = [
        mp.Process(target=_process_worker, args=(f"P{i}", str(destination), queue))
        for i in range(count)
    ]
    for p in processes:
        p.start()
    for p in processes:
        p.join(timeout=120)

    outcomes = [queue.get() for _ in processes]
    assert destination.exists(), "at least one process should promote an output"
    final = destination.read_bytes()
    assert final.startswith(PAYLOAD_PREFIX), f"destination is torn/non-marker: {final!r}"
    assert not _partials(tmp_path), f"partial stages leaked: {[p.name for p in _partials(tmp_path)]}"

    errors = [o for o in outcomes if o["status"] == "error"]
    # FileExistsError from the upfront check is expected under the race; other
    # exception classes would indicate a real defect.
    for o in errors:
        assert "FileExistsError" in o["exc"], f"unexpected child failure: {o}"


# --------------------------------------------------------------------------- #
# Pre-existing stale stage: own cleanup must not depend on sweeping others
# --------------------------------------------------------------------------- #


def test_conversion_succeeds_with_a_preexisting_stale_partial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A foreign stale stage must not block a fresh conversion.

    Sweeping leftovers from a previous crash is a separate housekeeping
    concern; this test only locks that the current call stages its own unique
    file, promotes cleanly, and removes its own stage.
    """
    stale = tmp_path / ".run.mzml.999999.partial"
    stale.write_bytes(b"stale-crash-leftover")
    _install_reader(monkeypatch, _FakeReader("fake.d"))
    _install_writer(monkeypatch, _recording_writer("S"))
    destination = tmp_path / "run.mzml"

    convert_mod.convert("fake.d", destination, output_format="mzml")

    assert destination.read_bytes() == _marker("S")
    own_leftovers = [p for p in _partials(tmp_path) if p != stale]
    assert not own_leftovers

# --------------------------------------------------------------------------- #
# Same-directory file locks: POSIX flock contract (promote + ABF pair)
# --------------------------------------------------------------------------- #
#
# Contract pinned by this section:
#
# * both the convert promote lock and the ABF pair lock are taken with a
#   non-blocking exclusive ``fcntl.flock``; contention retries until a
#   ``time.monotonic()`` deadline;
# * the stable lock sibling is created with ``O_CREAT`` and retained after
#   release; the kernel releases the lock automatically if the holder
#   crashes, so there is no owner token, no wall-clock staleness scan, and no
#   stale-file deletion / unlink in the acquire or release path;
# * retry is limited to ``EAGAIN``/``EACCES``; ``EBADF``/``EINVAL`` propagate
#   immediately;
# * the release helper takes a single ``(path, fd)`` handle; the convert /
#   writer ``finally`` blocks must not pass a token or a second argument.


def _short_lock_timeouts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(convert_mod, "_PROMOTE_LOCK_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(convert_mod, "_PROMOTE_LOCK_RETRY_SECONDS", 0.002)
    monkeypatch.setattr(abf_writer, "_PAIR_LOCK_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(abf_writer, "_PAIR_LOCK_RETRY_SECONDS", 0.002)


def _lock_family(kind: str) -> tuple[Any, Any, Any, Any]:
    if kind == "promote":
        return (
            convert_mod,
            convert_mod._acquire_promote_lock,
            convert_mod._release_promote_lock,
            convert_mod._promote_lock_path,
        )
    return (
        abf_writer,
        abf_writer._acquire_pair_lock,
        abf_writer._release_pair_lock,
        abf_writer._pair_lock_path,
    )


def _source_text(module: Any) -> str:
    return Path(module.__file__).read_text(encoding="utf-8")


def _tic_channel() -> Chromatogram:
    times = np.arange(120, dtype=np.float64) * 0.01
    rng = np.random.default_rng(0)
    intensities = 100.0 * np.sin(2 * np.pi * 3 * times) + rng.normal(
        0.0, 1.0, times.size
    )
    return Chromatogram(id="TIC", times=times, intensities=intensities, kind="TIC")


# --- Release arity and convert finally regression --------------------------- #


@pytest.mark.parametrize("kind", ["promote", "pair"])
def test_release_helper_takes_single_handle_argument(kind: str) -> None:
    _module, _acquire, release, _path = _lock_family(kind)
    params = list(inspect.signature(release).parameters.values())
    assert len(params) == 1, f"{kind}: release must take the handle only"


def test_non_abf_convert_releases_promote_lock_without_type_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Minimal non-ABF path: finally must release the handle, no token arg."""
    reader = _FakeReader("fake.d")
    _install_reader(monkeypatch, reader)
    _install_writer(monkeypatch, _recording_writer("OK"))
    destination = tmp_path / "run.mzml"

    convert_mod.convert("fake.d", destination, output_format="mzml")

    # The promote flock must be released; a fresh acquire succeeds and no
    # token/second-argument TypeError leaked from the finally block.
    handle = convert_mod._acquire_promote_lock(
        convert_mod._promote_lock_path(destination)
    )
    convert_mod._release_promote_lock(handle)


def test_abf_convert_releases_promote_and_pair_locks_without_type_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ABF path: both promote and pair flocks released, no TypeError."""
    reader = _FakeReader("fake.d")
    reader.chroms = [_tic_channel()]
    _install_reader(monkeypatch, reader)
    _install_writer(monkeypatch, abf_writer.write_abf)
    destination = tmp_path / "trace.abf"

    convert_mod.convert("fake.d", destination, output_format="abf")

    promote = convert_mod._promote_lock_path(destination)
    promote_handle = convert_mod._acquire_promote_lock(promote)
    convert_mod._release_promote_lock(promote_handle)

    pair = abf_writer._pair_lock_path(destination)
    pair_handle = abf_writer._acquire_pair_lock(pair)
    abf_writer._release_pair_lock(pair_handle)


def test_convert_exception_path_releases_promote_lock_without_type_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Writer failure: the finally block still releases the promote handle."""
    reader = _FakeReader("fake.d")
    _install_reader(monkeypatch, reader)

    def boom_writer(items: Any, output: Any, **options: Any) -> int:
        raise RuntimeError("boom after staging")

    _install_writer(monkeypatch, boom_writer)
    destination = tmp_path / "run.mzml"

    with pytest.raises(RuntimeError, match="boom"):
        convert_mod.convert("fake.d", destination, output_format="mzml")

    handle = convert_mod._acquire_promote_lock(
        convert_mod._promote_lock_path(destination)
    )
    convert_mod._release_promote_lock(handle)


def test_convert_finally_releases_handle_without_token_argument() -> None:
    text = _source_text(convert_mod)
    assert "_release_promote_lock(lock_handle)" in text
    # A two-arg release call (handle, token) would mean the rejected
    # stale-steal token scheme is still wired into the finally block.
    for line in text.splitlines():
        if "_release_promote_lock(" in line and not line.strip().startswith("def "):
            rest = line.split("_release_promote_lock(", 1)[1]
            assert "," not in rest, f"two-arg release call: {line}"


# --- ABF pair lock migrated to flock; no O_EXCL mixed state ----------------- #


@pytest.mark.parametrize("kind", ["promote", "pair"])
def test_lock_uses_flock_and_not_o_excl(kind: str) -> None:
    module, _acquire, _release, _path = _lock_family(kind)
    text = _source_text(module)
    assert "fcntl.flock" in text, f"{kind}: acquire does not use flock"
    assert "O_EXCL" not in text, f"{kind}: O_EXCL mixed-state lock still present"


# --- flock retry classification: EAGAIN/EACCES retry; EBADF/EINVAL raise --- #


def _install_flock_fake(
    monkeypatch: pytest.MonkeyPatch, module: Any, outcomes: list[BaseException]
) -> dict[str, int]:
    real_flock = module.fcntl.flock
    calls = {"n": 0}

    def fake(fd: int, op: int) -> None:
        if op & fcntl.LOCK_UN:  # release unlock; not an acquire attempt
            return real_flock(fd, op)
        calls["n"] += 1
        if calls["n"] <= len(outcomes) and outcomes[calls["n"] - 1] is not None:
            raise outcomes[calls["n"] - 1]
        real_flock(fd, op)

    monkeypatch.setattr(module.fcntl, "flock", fake)
    return calls


@pytest.mark.parametrize("kind", ["promote", "pair"])
def test_flock_retries_on_eagain_then_succeeds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    module, acquire, release, path_for = _lock_family(kind)
    lock = path_for(tmp_path / f"eagain-{kind}.out")
    calls = _install_flock_fake(
        monkeypatch, module, [BlockingIOError(errno.EAGAIN, "would block")]
    )

    handle = acquire(lock)
    release(handle)
    assert calls["n"] == 2, "EAGAIN must be retried, not fatal"


@pytest.mark.parametrize("kind", ["promote", "pair"])
def test_flock_retries_on_eacces_then_succeeds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    module, acquire, release, path_for = _lock_family(kind)
    lock = path_for(tmp_path / f"eacces-{kind}.out")
    calls = _install_flock_fake(
        monkeypatch, module, [PermissionError(errno.EACCES, "permission denied")]
    )

    handle = acquire(lock)
    release(handle)
    assert calls["n"] == 2, "EACCES must be retried, not fatal"


@pytest.mark.parametrize("code", [errno.EBADF, errno.EINVAL])
@pytest.mark.parametrize("kind", ["promote", "pair"])
def test_flock_fatal_errno_propagates_without_retry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    code: int,
) -> None:
    module, acquire, _release, path_for = _lock_family(kind)
    lock = path_for(tmp_path / f"fatal-{kind}.out")
    calls = _install_flock_fake(
        monkeypatch, module, [OSError(code, os.strerror(code))]
    )

    with pytest.raises(OSError) as exc_info:
        acquire(lock)
    assert exc_info.value.errno == code
    assert calls["n"] == 1, f"{os.strerror(code)} must propagate on first call"


# --- Core flock invariants ------------------------------------------------- #


def test_active_holder_blocks_waiter_until_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A live holder excludes waiters; after release the next caller proceeds."""
    _short_lock_timeouts(monkeypatch)
    for kind in ("promote", "pair"):
        _module, acquire, release, path_for = _lock_family(kind)
        lock = path_for(tmp_path / f"active-{kind}.out")
        holder = acquire(lock)
        try:
            with pytest.raises(TimeoutError):
                acquire(lock)
        finally:
            release(holder)
        second = acquire(lock)
        release(second)


@pytest.mark.parametrize("kind", ["promote", "pair"])
def test_lock_file_is_retained_after_release(tmp_path: Path, kind: str) -> None:
    """The stable lock sibling is kept on disk; release unlocks, never deletes."""
    _module, acquire, release, path_for = _lock_family(kind)
    lock = path_for(tmp_path / f"retain-{kind}.out")
    handle = acquire(lock)
    release(handle)
    assert lock.exists(), f"{kind}: lock sibling deleted on release"


def _crash_worker(lock_path: str, kind: str, queue: mp.Queue) -> None:
    mod = import_module(
        "agilent_raw.convert" if kind == "promote" else "agilent_raw.writers.abf"
    )
    acquire = (
        mod._acquire_promote_lock if kind == "promote" else mod._acquire_pair_lock
    )
    acquire(Path(lock_path))
    os._exit(3)  # hard crash: no release, no finally


@pytest.mark.parametrize("kind", ["promote", "pair"])
def test_kernel_releases_lock_when_holder_process_dies(
    tmp_path: Path, kind: str
) -> None:
    """A crashed holder's flock is released by the kernel; the lock is free."""
    _module, acquire, release, path_for = _lock_family(kind)
    lock = path_for(tmp_path / f"crash-{kind}.out")
    queue: mp.Queue = mp.Queue()
    proc = mp.Process(target=_crash_worker, args=(str(lock), kind, queue))
    proc.start()
    proc.join(timeout=120)
    assert proc.exitcode == 3

    handle = acquire(lock)
    release(handle)


def test_lock_threads_exclude_concurrent_holders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Concurrent threads to one lock: mutual exclusion, peak active = 1."""
    _short_lock_timeouts(monkeypatch)
    workers = 8
    for kind in ("promote", "pair"):
        _module, acquire, release, path_for = _lock_family(kind)
        lock = path_for(tmp_path / f"thread-{kind}.out")
        barrier = threading.Barrier(workers)
        counter = 0
        active = 0
        max_active = 0
        state = threading.Lock()
        errors: list[str] = []

        def worker() -> None:
            nonlocal counter, active, max_active
            try:
                barrier.wait()
                handle = acquire(lock)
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
            except Exception as exc:  # red team: record, do not mask
                with state:
                    errors.append(repr(exc))

        threads = [threading.Thread(target=worker) for _ in range(workers)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert not errors, f"{kind}: unexpected worker errors: {errors}"
        assert counter == workers, f"{kind}: not every worker entered the section"
        assert max_active == 1, f"{kind}: concurrent holders leaked: peak={max_active}"


def _lock_process_worker(lock_path: str, kind: str, queue: mp.Queue) -> None:
    mod = import_module(
        "agilent_raw.convert" if kind == "promote" else "agilent_raw.writers.abf"
    )
    acquire = (
        mod._acquire_promote_lock if kind == "promote" else mod._acquire_pair_lock
    )
    release = (
        mod._release_promote_lock if kind == "promote" else mod._release_pair_lock
    )
    try:
        handle = acquire(Path(lock_path))
        time.sleep(0.01)
        release(handle)
        queue.put({"status": "ok"})
    except Exception as exc:
        queue.put({"status": "error", "exc": repr(exc)})


def test_lock_processes_serialize_and_retain_sibling(tmp_path: Path) -> None:
    """Concurrent processes serialize on the flock; the sibling is retained."""
    for kind in ("promote", "pair"):
        _module, _acquire, _release, path_for = _lock_family(kind)
        lock = path_for(tmp_path / f"proc-{kind}.out")
        queue: mp.Queue = mp.Queue()
        count = 4
        processes = [
            mp.Process(
                target=_lock_process_worker, args=(str(lock), kind, queue)
            )
            for _ in range(count)
        ]
        for p in processes:
            p.start()
        for p in processes:
            p.join(timeout=120)
        outcomes = [queue.get() for _ in processes]
        errors = [o for o in outcomes if o["status"] != "ok"]
        assert not errors, f"{kind}: process lock errors: {errors}"
        assert lock.exists(), f"{kind}: sibling removed after process release"


def test_exception_releases_flock_so_lock_is_reacquirable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An exception in the critical section drops the flock; the sibling stays."""
    _short_lock_timeouts(monkeypatch)
    for kind in ("promote", "pair"):
        _module, acquire, release, path_for = _lock_family(kind)
        lock = path_for(tmp_path / f"exc-{kind}.out")
        handle = acquire(lock)
        try:
            with pytest.raises(RuntimeError, match="boom"):
                raise RuntimeError(f"{kind} boom after lock")
        finally:
            release(handle)
        second = acquire(lock)
        release(second)
        assert lock.exists()


# --- No stale stealing: acquire/release never unlink the lock sibling ------ #


def test_lock_acquire_and_release_never_unlink_lock_path() -> None:
    for module in (convert_mod, abf_writer):
        text = _source_text(module)
        for fn in (
            "_acquire_promote_lock",
            "_release_promote_lock",
            "_acquire_pair_lock",
            "_release_pair_lock",
        ):
            if f"def {fn}" not in text:
                continue
            start = text.index(f"def {fn}")
            rest = text[start:]
            next_def = rest.find("\ndef ", 1)
            body = rest if next_def == -1 else rest[:next_def]
            assert "unlink" not in body, f"{fn} deletes the lock sibling"


def test_released_old_holder_cannot_delete_new_holder_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Precise interleaving regression for the rejected stale-steal scheme.

    Sequence the old scheme mishandled: A reads the lock as stale, the old
    owner releases, C takes a fresh lock on the same sibling, then A's
    cleanup unlinks C's lock. Under the flock design there is no unlink in
    the release path: after A finishes and C holds, C's sibling survives and
    stays exclusive.
    """
    _short_lock_timeouts(monkeypatch)
    for kind in ("promote", "pair"):
        _module, acquire, release, path_for = _lock_family(kind)
        lock = path_for(tmp_path / f"interleave-{kind}.out")

        old = acquire(lock)
        release(old)  # old holder finished; stable sibling retained

        new = acquire(lock)  # replacement holder on the same sibling
        try:
            with pytest.raises(TimeoutError):
                acquire(lock)  # new holder is still exclusive
            assert lock.exists(), f"{kind}: new holder's sibling disappeared"
        finally:
            release(new)


# --- Lock ordering and failure release on the ABF path ---------------------- #


def test_abf_pair_lock_is_acquired_inside_promote_section(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ABF order: promote held first; pair nested inside it; both released."""
    reader = _FakeReader("fake.d")
    reader.chroms = [_tic_channel()]
    _install_reader(monkeypatch, reader)
    _install_writer(monkeypatch, abf_writer.write_abf)
    destination = tmp_path / "trace.abf"
    promote = convert_mod._promote_lock_path(destination)
    seen: dict[str, Any] = {}
    original_pair_acquire = abf_writer._acquire_pair_lock

    def recording_pair(lock_path: Path) -> tuple[Path, int]:
        probe = os.open(str(promote), os.O_RDWR)
        try:
            fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
            seen["promote_free"] = True
        except OSError:
            seen["promote_free"] = False
        finally:
            os.close(probe)
        return original_pair_acquire(lock_path)

    monkeypatch.setattr(abf_writer, "_acquire_pair_lock", recording_pair)

    convert_mod.convert("fake.d", destination, output_format="abf")

    assert seen.get("promote_free") is False, "pair lock taken before promote"
    promote_handle = convert_mod._acquire_promote_lock(promote)
    convert_mod._release_promote_lock(promote_handle)
    pair = abf_writer._pair_lock_path(destination)
    pair_handle = abf_writer._acquire_pair_lock(pair)
    abf_writer._release_pair_lock(pair_handle)


def test_abf_failure_releases_promote_flock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Writer failure after the promote lock is taken must drop that flock."""
    reader = _FakeReader("fake.d")
    reader.chroms = [_tic_channel()]
    _install_reader(monkeypatch, reader)

    def boom_writer(chromatograms: Any, output: Any, **options: Any) -> int:
        raise RuntimeError("abf boom after promote")

    _install_writer(monkeypatch, boom_writer)
    destination = tmp_path / "trace.abf"

    with pytest.raises(RuntimeError, match="abf boom"):
        convert_mod.convert("fake.d", destination, output_format="abf")

    handle = convert_mod._acquire_promote_lock(
        convert_mod._promote_lock_path(destination)
    )
    convert_mod._release_promote_lock(handle)


# --- Static clock and lock-mode guards -------------------------------------- #


def test_lock_deadline_uses_monotonic_no_wall_clock() -> None:
    for module in (convert_mod, abf_writer):
        text = _source_text(module)
        assert "time.monotonic()" in text, f"{module.__name__}: no monotonic deadline"
        for forbidden in (
            "time.time(",
            "time.time_ns(",
            "datetime.now",
            "fromtimestamp",
        ):
            assert forbidden not in text, (
                f"{module.__name__}: {forbidden} present in lock path"
            )


def test_lock_flock_is_exclusive_nonblocking() -> None:
    for module in (convert_mod, abf_writer):
        text = _source_text(module)
        assert "LOCK_EX" in text, f"{module.__name__}: not an exclusive flock"
        assert "LOCK_NB" in text, f"{module.__name__}: flock blocks instead of NB"
        assert "LOCK_SH" not in text, f"{module.__name__}: shared flock leaked"


# --- Orphan classification: released .lock allowed; partial residue rejected - #


def _acceptance_orphans(directory: Path) -> list[Path]:
    """Mirror the acceptance-suite orphan classifier.

    A retained, released advisory ``.lock`` sibling is allowed; any staged
    ``.partial`` payload or ``.partial.json`` sidecar is still an orphan.
    """
    return [
        path
        for path in directory.glob("*.partial*")
        if not path.name.endswith(".lock")
    ]


def test_released_lock_siblings_are_exempt_from_orphan_glob(tmp_path: Path) -> None:
    for name in (".run.abf.promote.lock", ".run.abf.pair.lock"):
        (tmp_path / name).write_text("released flock sibling")
    assert _acceptance_orphans(tmp_path) == []


def test_partial_payload_and_sidecar_residue_still_flagged(
    tmp_path: Path,
) -> None:
    """The lock exemption must not mask a half-written stage or sidecar."""
    (tmp_path / ".run.abf.abc123.partial").write_bytes(b"half-written")
    (tmp_path / ".run.abf.abc123.partial.json").write_text('{"lossy": true}')

    orphans = _acceptance_orphans(tmp_path)
    assert len(orphans) == 2, f"partial residue hidden by lock exemption: {orphans}"
    assert all(not p.name.endswith(".lock") for p in orphans)


def test_successful_abf_conversion_leaves_no_partial_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Real ABF path: released lock siblings may remain; no partial stage does."""
    reader = _FakeReader("fake.d")
    reader.chroms = [_tic_channel()]
    _install_reader(monkeypatch, reader)
    _install_writer(monkeypatch, abf_writer.write_abf)
    destination = tmp_path / "trace.abf"

    convert_mod.convert("fake.d", destination, output_format="abf")

    leftovers = list(tmp_path.iterdir())
    partial = [p.name for p in leftovers if ".partial" in p.name]
    assert not partial, f"partial stage/sidecar leaked: {partial}"
    locks = [p.name for p in leftovers if p.name.endswith(".lock")]
    assert locks, "expected retained released lock siblings"


def test_acceptance_orphan_check_still_scans_partial_and_exempts_only_lock() -> None:
    """Pin the acceptance suite: the glob for partials stays, exemption is
    limited to the ``.lock`` suffix — not a blanket ignore of lock-like names.
    """
    text = (ROOT / "tests" / "test_notebook_acceptance.py").read_text(
        encoding="utf-8"
    )
    assert "*.partial*" in text, "partial-stage glob was removed"
    assert 'endswith(".lock")' in text, "lock exemption no longer suffix-scoped"
