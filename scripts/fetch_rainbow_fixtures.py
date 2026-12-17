#!/usr/bin/env python3
"""Opt-in downloader for the pinned rainbow validation fixtures.

The four ``<color>.D`` bundles below come from the public ``evanyeyeye/rainbow``
test corpus at a fixed commit. Their measurement-data redistribution rights are
unresolved (see ``docs/FIXTURE_DATA_RIGHTS.md``), so they are **never committed**
to this repository: they live only in the gitignored local ``tests/fixtures``
directory and are fetched on demand.

Usage (contract with the notebook / test agents)::

    python scripts/fetch_rainbow_fixtures.py --fixtures amber orange copper gold

Only the Python standard library is used. Each fetched file is verified against
an embedded ``<relative path, SHA-256>`` manifest pinned to the upstream commit.
Existing files that match the manifest are skipped; mismatches are rejected
unless ``--force`` is passed. Downloads land in a hidden staging directory and
are moved into place atomically; a failed run leaves no partial target file.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

REPO = "evanyeyeye/rainbow"
COMMIT = "64d45b034f74b3f004f6419ca54057178a37a2f2"
UPSTREAM_INPUTS = "tests/inputs"
CODELOAD_URL = f"https://codeload.github.com/{REPO}/tar.gz/{COMMIT}"

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_FIXTURE_ROOT = REPO_ROOT / "tests" / "fixtures"

# fixture id -> (bundle directory, [(relative path, sha256), ...])
# Paths are relative to the bundle directory; hashes were computed from the
# pinned upstream commit ``COMMIT`` and cross-checked byte-for-byte against
# local copies on 2026-12-17.
FIXTURES: dict[str, dict[str, object]] = {
    "amber": {
        "bundle": "amber.D",
        "files": [
            ("AcqData/DefaultMassCal.xml", "b6986d0b32bb475d681cc8d940e50e653c4573af1a3e70eeb1bcca91808f64b8"),
            ("AcqData/MSMassCal.bin", "c09c3c7677599e5065c9d3feb7fa77263e765bcc64949daca0ccc54d8caca9a7"),
            ("AcqData/MSProfile.bin", "d4a48a0e09d996f23f77e4b7b7e261d6f19b2b65da6a349d05afe48d9af9f169"),
            ("AcqData/MSScan.bin", "f60c1647469b64fb5f241fa4ae69002f8d9476f8b2751a803054e542df100859"),
            ("AcqData/MSScan.xsd", "8f0dcaf911c440167f03c94972ac8ae18d7f0c2a1f504f05097164ae14992772"),
        ],
    },
    "copper": {
        "bundle": "copper.D",
        "files": [
            ("AcqData/DefaultMassCal.xml", "d866f30adf539e625bce1e50073b724e358959be8df1ece6114be5fbfa5b08de"),
            ("AcqData/MSPeak.bin", "cba0d1a2ea1794588406ac5285b9570799f9a71327eb8fdc0e25c57b5e77f6a4"),
            ("AcqData/MSProfile.bin", "f212057b0ecd370587395b88089879d7615b58194bd00e1079e6daafed1af465"),
            ("AcqData/MSScan.bin", "abc6c38b73749824905168a953969f567fcda419def84971a28bb87cf75eb8e1"),
            ("AcqData/MSScan.xsd", "0662339fecc71b7c48b65da1e00436da5229f8cfb8b8143ab82b92557db64dd8"),
            ("AcqData/MSTS.xml", "26c9b89e9899aa90befe84df43826b2a8495e126c1709684a9ef7d93f02e0bf9"),
        ],
    },
    "gold": {
        "bundle": "gold.D",
        "files": [
            ("AcqData/DefaultMassCal.xml", "d866f30adf539e625bce1e50073b724e358959be8df1ece6114be5fbfa5b08de"),
            ("AcqData/MSPeak.bin", "cba0d1a2ea1794588406ac5285b9570799f9a71327eb8fdc0e25c57b5e77f6a4"),
            ("AcqData/MSProfile.bin", "f212057b0ecd370587395b88089879d7615b58194bd00e1079e6daafed1af465"),
            ("AcqData/MSScan.bin", "4329b198e27a5baa1bda8abd3d17c3223f3d081e297456d264c55c1dae40bf18"),
            ("AcqData/MSScan.xsd", "0662339fecc71b7c48b65da1e00436da5229f8cfb8b8143ab82b92557db64dd8"),
            ("AcqData/MSTS.xml", "3ad7d096d1dbdc69d3ef92483e5f8c39436449d6336b254587053a2686035dc3"),
        ],
    },
    "orange": {
        "bundle": "orange.D",
        "files": [
            ("ACQ.M/ACQ.MS", "62a2fe50154d22c9a976af28a76144795354d87fe5c14ad038f800adf66f7e32"),
            ("ACQ.M/ACQ.TXT", "c2d5355568baf0f83e6ecb2cce827c3eeb5769d8db2934c18a7a87cd4056ba79"),
            ("ACQ.M/ADC1.MTH", "9a6129ad452b5947bcfd69510b7d8b175198233e9f0434d351879e29d58a4b34"),
            ("ACQ.M/DAMETHOD.REG", "9f53cb06a32ddfe297e57ebe1dca104b69fdfa816aba2c865d0c9ffecdb774ab"),
            ("ACQ.M/EZXSMETH.INI", "f2b42f9d964d6705f2e647a042601ab93ddba6e70811729995477a73ef3ca386"),
            ("ACQ.M/FIA.REG", "ff1c4833c674eb427d66f0546db211609b5f1215c7951bfe8eb00f591154a082"),
            ("ACQ.M/INFO.MTH", "720d1bedef0c3c701b74605526ead605fe5399a3e9ba003405176953dbba4caf"),
            ("ACQ.M/LDAD1.REG", "e97387a860c819b3948f0ec4d7cb9c66cf3323a92c69279742cd14dd53ab1e64"),
            ("ACQ.M/LPMP1.REG", "43551a44e8e371b50f97a5c6e7295c0046d6e4129b675f14d73cf9e5a740dfa5"),
            ("ACQ.M/LTHM1.REG", "f4fb831a6df0b6dc5922ea36150436d80007947dd9757ba8ef91e275035fdada"),
            ("ACQ.M/LWLS1.REG", "6a5fdf33867368ffe0b5f49af2ef4983a9b4e474ecc9b4e2be5bfa49e6d7a70c"),
            ("ACQ.M/RECALIB.MTH", "67abc9c2d230066ba534f94fc0ed4c5bebda8ad31e52f602354e5832d4835f57"),
            ("ACQ.M/rpthead.txt", "31e555f78aeadddee223efe071ba348b781725f8612f049d738acd89631d27d2"),
            ("ACQ.M/smpl_pur.mth", "a42f71088b8a42f43ad38d1904144a1e84b6edd6733b774984dbc16cae2279c1"),
            ("ACQRES.REG", "3953ad5e24b8d0c650f5d4a3dd5b5adeecb5787da9a0bed19a0cf24284e8fa59"),
            ("ADC1A.CH", "e1048a93753a0696b3a20eab3edb2d6de3e35ef8dc3d58a3248cf74178bf9ba4"),
            ("DA.M/ACQ.MS", "62a2fe50154d22c9a976af28a76144795354d87fe5c14ad038f800adf66f7e32"),
            ("DA.M/ADC1.MTH", "9a6129ad452b5947bcfd69510b7d8b175198233e9f0434d351879e29d58a4b34"),
            ("DA.M/DAMETHOD.REG", "9f53cb06a32ddfe297e57ebe1dca104b69fdfa816aba2c865d0c9ffecdb774ab"),
            ("DA.M/EZXSMETH.INI", "f2b42f9d964d6705f2e647a042601ab93ddba6e70811729995477a73ef3ca386"),
            ("DA.M/FIA.REG", "ff1c4833c674eb427d66f0546db211609b5f1215c7951bfe8eb00f591154a082"),
            ("DA.M/INFO.MTH", "720d1bedef0c3c701b74605526ead605fe5399a3e9ba003405176953dbba4caf"),
            ("DA.M/LDAD1.REG", "e97387a860c819b3948f0ec4d7cb9c66cf3323a92c69279742cd14dd53ab1e64"),
            ("DA.M/LPMP1.REG", "43551a44e8e371b50f97a5c6e7295c0046d6e4129b675f14d73cf9e5a740dfa5"),
            ("DA.M/LTHM1.REG", "f4fb831a6df0b6dc5922ea36150436d80007947dd9757ba8ef91e275035fdada"),
            ("DA.M/LWLS1.REG", "6a5fdf33867368ffe0b5f49af2ef4983a9b4e474ecc9b4e2be5bfa49e6d7a70c"),
            ("DA.M/RECALIB.MTH", "67abc9c2d230066ba534f94fc0ed4c5bebda8ad31e52f602354e5832d4835f57"),
            ("DA.M/rpthead.txt", "31e555f78aeadddee223efe071ba348b781725f8612f049d738acd89631d27d2"),
            ("DA.M/smpl_pur.mth", "a42f71088b8a42f43ad38d1904144a1e84b6edd6733b774984dbc16cae2279c1"),
            ("LCDIAG.REG", "71e950596648617b12333750fe3f6380024e6457acd1dcdc6a217ecdc46d979c"),
            ("MSACQINF.REG", "713f58d979c63e8dcc8b4a73b61c4402bd64e70a2b552c2732a9baa6717d38a0"),
            ("MSD1.MS", "535057d697204766e4ef8b580b16b493ec53c9132adff78fff32487121aa83dc"),
            ("MSDIAG.REG", "59f2c446e4f429d1aa88e404190903722703437d8865516f42cb85b9f5d34df1"),
            ("MSPARMS.txt", "bd7f9d38bf0ddad8615eeeeacc45ce7570a71604bd02409305bfa3a2ed6e7e37"),
            ("RUN.LOG", "0458a9842f348ce6e7a7afec8b933a14e2f512826289782149412a453804387f"),
            ("SAMPLE.MAC", "fbff7540dedbdeb95b5fa8a9afbdaea52fabd2fff7a4c3ca22ca4eb6b84bb40a"),
            ("SAMPLE.MAC.bak", "fbff7540dedbdeb95b5fa8a9afbdaea52fabd2fff7a4c3ca22ca4eb6b84bb40a"),
            ("tgtmass.ini", "bf8bcedca00758c1d121485d561936d424b28f355e72c7c0ce26788590adb4c7"),
        ],
    },
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _classify(fixture: str, root: Path) -> tuple[list[tuple[str, str]], list[tuple[str, str, str]], list[tuple[str, str]]]:
    """Return (missing, mismatch, ok) entries for one fixture."""
    bundle = FIXTURES[fixture]["bundle"]
    missing: list[tuple[str, str]] = []
    mismatch: list[tuple[str, str, str]] = []
    ok: list[tuple[str, str]] = []
    for rel, expected in FIXTURES[fixture]["files"]:
        target = root / bundle / rel
        if not target.exists():
            missing.append((rel, expected))
            continue
        actual = _sha256(target)
        if actual != expected:
            mismatch.append((rel, expected, actual))
        else:
            ok.append((rel, expected))
    return missing, mismatch, ok


def _download_tarball(dest: Path) -> None:
    request = urllib.request.Request(CODELOAD_URL, headers={"User-Agent": "agilent-raw-fixture-fetch"})
    with urllib.request.urlopen(request, timeout=120) as response, dest.open("wb") as out:
        shutil.copyfileobj(response, out)


def _safe_member_name(name: str) -> str:
    """Reject absolute paths and ``..`` traversal in tarball members."""
    norm = os.path.normpath(name)
    if norm.startswith("/") or norm.split(os.sep)[0] == "..":
        raise ValueError(f"unsafe tarball member path: {name!r}")
    return norm


def _extract_bundles(tarball: Path, staging: Path, bundles: list[str]) -> dict[str, Path]:
    """Extract the requested bundle directories; map bundle -> staged dir."""
    prefix_prefix = f"rainbow-{COMMIT}/{UPSTREAM_INPUTS}/"
    staged: dict[str, Path] = {}
    with tarfile.open(tarball, "r:gz") as archive:
        for member in archive.getmembers():
            if not member.isfile():
                continue
            safe = _safe_member_name(member.name)
            if prefix_prefix not in safe:
                continue
            rel = safe.split(prefix_prefix, 1)[1]
            bundle_name, _, inner = rel.partition("/")
            if bundle_name not in bundles:
                continue
            target = staging / bundle_name / inner
            target.parent.mkdir(parents=True, exist_ok=True)
            extracted = archive.extractfile(member)
            if extracted is None:
                raise ValueError(f"cannot read member: {member.name}")
            with extracted, target.open("wb") as out:
                shutil.copyfileobj(extracted, out)
            staged.setdefault(bundle_name, staging / bundle_name)
    return staged


def _place(staged_file: Path, target: Path) -> None:
    """Atomically move a verified staged file into place via a ``.partial`` sidecar."""
    target.parent.mkdir(parents=True, exist_ok=True)
    sidecar = target.with_name(f".{target.name}.partial")
    shutil.copyfile(staged_file, sidecar)
    os.replace(sidecar, target)


def fetch(fixtures: list[str], root: Path, force: bool) -> int:
    unknown = sorted(set(fixtures) - set(FIXTURES))
    if unknown:
        print(f"error: unknown fixture(s): {', '.join(unknown)}; "
              f"choose from: {', '.join(sorted(FIXTURES))}", file=sys.stderr)
        return 2

    root.mkdir(parents=True, exist_ok=True)
    todo: dict[str, list[tuple[str, str]]] = {}
    mismatches: list[str] = []

    for fixture in fixtures:
        missing, mismatch, ok = _classify(fixture, root)
        bundle = FIXTURES[fixture]["bundle"]
        for rel, expected, actual in mismatch:
            mismatches.append(f"  {bundle}/{rel}: expected {expected[:12]}…, got {actual[:12]}…")
        if mismatch and not force:
            continue
        if missing or (mismatch and force):
            todo[fixture] = missing if not force else FIXTURES[fixture]["files"]
        else:
            print(f"skip {bundle}: all {len(ok)} files present and verified")

    if mismatches and not force:
        print("error: existing files do not match the pinned manifest; refusing to overwrite.\n"
              "Re-run with --force to refetch and replace them.\n" + "\n".join(mismatches),
              file=sys.stderr)
        return 2

    if not todo:
        return 0

    bundles = [str(FIXTURES[f]["bundle"]) for f in todo]
    print(f"fetching {', '.join(bundles)} from {CODELOAD_URL}")
    staging = Path(tempfile.mkdtemp(prefix=".fetch-", dir=root))
    try:
        tarball = staging / "rainbow.tar.gz"
        try:
            _download_tarball(tarball)
            staged_dirs = _extract_bundles(tarball, staging, bundles)
        except Exception as exc:  # noqa: BLE001 - surface any download/extract failure
            print(f"error: download/extraction failed: {exc}", file=sys.stderr)
            return 3

        for fixture, needed in todo.items():
            bundle = FIXTURES[fixture]["bundle"]
            staged_root = staged_dirs[bundle]
            for rel, expected in needed:
                staged_file = staged_root / rel
                if not staged_file.exists():
                    print(f"error: upstream archive is missing {bundle}/{rel}", file=sys.stderr)
                    return 3
                actual = _sha256(staged_file)
                if actual != expected:
                    print(f"error: staged {bundle}/{rel} hash mismatch "
                          f"(expected {expected[:12]}…, got {actual[:12]}…)", file=sys.stderr)
                    return 3
                _place(staged_file, root / bundle / rel)
            print(f"ok {bundle}: {len(needed)} file(s) verified and placed")
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fixtures", nargs="+", default=sorted(FIXTURES),
                        choices=sorted(FIXTURES), help="fixture ids to fetch (default: all)")
    parser.add_argument("--root", type=Path, default=DEFAULT_FIXTURE_ROOT,
                        help="fixture root directory (default: tests/fixtures)")
    parser.add_argument("--force", action="store_true",
                        help="replace files that mismatch the pinned manifest")
    parser.add_argument("--list", action="store_true", help="print the pinned manifest and exit")
    args = parser.parse_args(argv)

    if args.list:
        print(f"commit: {COMMIT}")
        for fixture in sorted(FIXTURES):
            bundle = FIXTURES[fixture]["bundle"]
            print(f"{fixture}: {bundle} ({len(FIXTURES[fixture]['files'])} files)")
        return 0

    return fetch(args.fixtures, args.root, args.force)


if __name__ == "__main__":
    raise SystemExit(main())
