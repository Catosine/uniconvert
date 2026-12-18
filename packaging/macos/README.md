# macOS packaging for UniConvert

This directory holds the macOS PyInstaller configuration and build helpers
for the UniConvert desktop app. Files covered here:

- `packaging/UniConvert.spec`
- `packaging/macos/**`

Windows and Linux packaging live under `packaging/windows/` and
`packaging/linux/`; `pyproject.toml` is not modified here.

## Status and boundary (read first)

- PyInstaller is **not a cross-compiler**. The `.app` and `.dmg` must be
  built on a real macOS host. The authoring environment for these files was
  Linux; **no `.app` or `.dmg` has been produced, launched, signed, or
  notarized there**, and nothing in this directory should be read as evidence
  that a macOS build works.
- v1 ships an **arm64-native** onedir `.app` only. Universal2 and an Intel
  native package are **out of scope** for v1. The reasons are summarized
  below and recorded in [`docs/PLATFORMS.md`](../../docs/PLATFORMS.md).
- An ad-hoc or unsigned bundle runs on the build machine only. It must not be
  described as passing Gatekeeper on other Macs. Public distribution requires
  Developer ID signing, hardened runtime, notarization, and stapling (see
  below).

## Prerequisites (macOS build host)

- macOS on Apple Silicon (arm64)
- Python 3.10–3.13 (`python3` on PATH, or override with `PYTHON=...`)
- Xcode Command Line Tools (needed for any sdist-built extension)
- Network access to install PySide6 Essentials, NumPy, PyInstaller and any
  opted-in optional backends from PyPI

## Build the app

From a repository checkout, on the macOS arm64 host:

```bash
./packaging/macos/build_app.sh
```

Output: `dist/macos/UniConvert.app`.

The script:

1. Refuses to run on non-macOS, and refuses non-arm64 hosts for v1.
2. Reuses (or creates) a repository-local `.venv`, installs `.[ui]` and
   `pyinstaller>=6.0,<7`. The macOS build is GUI-only: there is no
   core-only or CLI fallback bundle. Set `UC_FRESH_VENV=1` to delete an
   existing `.venv` and rebuild it from scratch; use this for validation
   builds so stale transitive wheels cannot leak into the bundle.
3. Pre-flight gate: before freezing, it imports `uniconvert.ui.app` and
   `PySide6`. Either check fails the build with an explicit error instead
   of producing a broken bundle that appears to build cleanly.
4. Freezes via `packaging/UniConvert.spec`: windowed onedir `.app`, entry
   `uniconvert.ui.app:main` delegated through `launcher_gui.py`.
5. Records the resolved dependency set in
   `dist/macos/version-manifest.txt` for reproducibility.

Optional backends are opt-in:

```bash
UC_BACKENDS=openaraw,rainbow,lzf ./packaging/macos/build_app.sh
```

Without this variable the bundle ships the core reader/writer path, NumPy,
`filelock` and PySide6 Essentials only. A missing optional backend stays a
clean `DependencyError` at runtime; it does not break `import uniconvert`.

## Build the DMG (optional)

```bash
./packaging/macos/build_dmg.sh
```

Output: `dist/macos/UniConvert.dmg` (UDZO-compressed, with an
`Applications` symlink for drag-install). The script wraps the `.app`
produced by `build_app.sh`. A polished Finder background/icon layout is out
of scope; `create-dmg` or `dmgbuild` would be the next step if needed.

## Architecture and optional-backend limits

The full wheel/arch matrix lives in
[`docs/PLATFORMS.md`](../../docs/PLATFORMS.md). macOS-relevant facts for v1:

| Component | macOS arm64 | macOS x86_64 | v1 handling |
| --- | --- | --- | --- |
| PySide6 Essentials | universal2 wheel; newer Qt 6.x wheels target macOS 14 | same | Bundled; Qt WebEngine explicitly excluded |
| NumPy | thin arm64 wheel | thin x86_64 wheel | Bundled; no universal2 wheel exists |
| `openaraw` | thin arm64 wheel | thin x86_64 wheel | Opt-in via `UC_BACKENDS`; abi3 Rust extension |
| `rainbow-api` | arm64 wheel only | **no wheel** (sdist only, untested) | Opt-in; LGPL-3.0-or-later; excluded on Python 3.10 by marker |
| `python-lzf` | **sdist only** | **sdist only** | Opt-in; C extension, build host needs a C compiler; ABI tracks Python minor version |

Consequences:

- **Universal2 is not feasible for v1**: Rainbow lacks a macOS x86_64 slice,
  NumPy/OpenARaw ship thin wheels, and `python-lzf` is sdist-only.
- Intel Macs are not a v1 target. Running the arm64 app under Rosetta 2
  would still hit the OpenARaw/Rainbow arch limits above; do not promise
  Intel support.
- A wheel existing for a tag is not proof the backend runs on that
  platform; runtime decoding remains pending real-machine verification.

## Bundle contents and exclusions

Included inside the bundle:

- The `uniconvert` package (core models, registry, readers, writers) and
  the `uniconvert.ui` package.
- NumPy, `filelock`, and the PySide6 Essentials modules actually imported.
- `LICENSE` and `NOTICE.md`, placed under `uniconvert_notices/` in the
  bundle Resources.

Explicitly **not** bundled:

- Qt WebEngine / WebChannel or any web runtime (the UI is Qt Widgets).
- Validation and notebook toolchain: `pymzml`, `pyteomics`, `pyabf`,
  `psims`, `matplotlib`, Jupyter/nbconvert, pytest.
- `lxml` is **not** excluded: the optional rainbow backend depends on it, so it
  stays collectible; it is not pulled in by the core path. This matches the
  `excludes` list in `../UniConvert.spec`.
- Reference software, vendor DLLs/SDKs/executables or proprietary binary
  blobs.
- Sample fixtures (`.D` acquisitions), converted outputs, local logs,
  notebooks, tests, caches, and feedback ZIPs. Real data is selected by the
  user at runtime through native dialogs.

## Licensing

- UniConvert original code: MIT (`LICENSE`). Third-party provenance is in
  `NOTICE.md`.
- **PySide6 (Qt for Python)**: LGPLv3 / commercial dual license. The frozen
  bundle keeps Qt as separate dynamic libraries (no static linking or
  vendored Qt source). LGPL conditions to observe before public release:
  retain the Qt license and copyright notices, keep dynamic linking so a
  user can relink against a modified Qt, and be prepared to provide the
  corresponding source/relinking material. A commercial Qt license changes
  these terms; confirm which applies before distribution.
- **rainbow-api** (only when the `rainbow` backend is opted in):
  LGPL-3.0-or-later, same family of obligations.
- **openaraw**: Apache-2.0. **NumPy**: BSD-3-Clause. **python-lzf**: BSD.
  Their notices are recorded in `NOTICE.md` and must travel with the bundle.

## Signing, notarization, and Gatekeeper

### Local / ad-hoc build (default)

`build_app.sh` without `UC_CODESIGN_IDENTITY` leaves PyInstaller's default
ad-hoc re-signing in place. Such a bundle:

- Runs on the build machine.
- Is blocked by Gatekeeper when copied to another Mac (quarantine
  attribute); the user would have to right-click → Open or approve it in
  System Settings.
- Must **not** be described as signed, notarized, or Gatekeeper-approved.

### Release chain (requires an Apple Developer account)

1. Obtain a **Developer ID Application** certificate.
2. Build with that identity and the hardened runtime entitlements:

   ```bash
   UC_CODESIGN_IDENTITY="Developer ID Application: <Name> (<TeamID>)" \
     ./packaging/macos/build_app.sh
   ```

   The entitlements file is `packaging/macos/UniConvert.entitlements`.
   Re-audit `disable-library-validation` once every bundled library is
   signed by the same Team ID.
3. Verify signatures before distribution:

   ```bash
   codesign --verify --deep --strict --verbose=2 \
     dist/macos/UniConvert.app
   spctl --assess --type execute dist/macos/UniConvert.app
   ```

4. Notarize (altool is decommissioned; use `notarytool`):

   ```bash
   xcrun notarytool submit dist/macos/UniConvert.dmg \
     --apple-id <apple-id> --team-id <team-id> --password <app-specific-password> \
     --wait
   ```

5. Staple the ticket so Gatekeeper can verify offline:

   ```bash
   xcrun stapler staple dist/macos/UniConvert.dmg
   xcrun stapler validate dist/macos/UniConvert.dmg
   ```

The `.app`, `.dmg` (and any `.pkg`) can each be notarized separately.
Certificate, Team ID, app-specific password, and notarization status are not
provisioned in this packaging setup.

## Files

| File | Purpose |
| --- | --- |
| `../UniConvert.spec` | PyInstaller spec: hidden imports, exclusions, notice data, arm64 windowed `.app` bundle |
| `launcher_gui.py` | Thin frozen entry wrapper delegating to `uniconvert.ui.app:main` |
| `build_app.sh` | Reproducible macOS arm64 build; venv, deps, freeze, manifest |
| `build_dmg.sh` | Optional UDZO `.dmg` staging and creation via `hdiutil` |
| `Info.plist` | Bundle metadata (identifier, version, minimum system, copyright) |
| `UniConvert.entitlements` | Hardened-runtime entitlements for the signed release build |

## Verification boundary

### Checked in the authoring environment (Linux, static only)

- Shell syntax (`bash -n`) for `build_app.sh` and `build_dmg.sh`.
- Python/AST parse of `launcher_gui.py` and `UniConvert.spec`.
- Consistency of hidden imports with the registry/convert lazy-load tables,
  the on-disk `uniconvert.ui` modules, and the `uniconvert.ui.app:main`
  entry contract.
- Bundle-exclusion list cross-checked against `docs/RELEASE.md` and
  `docs/PLATFORMS.md` boundary rules.

### Must be verified on a real macOS arm64 host before any claim works

- The pre-flight gate works: with the `ui` extra or PySide6 uninstalled,
  `build_app.sh` aborts before PyInstaller runs and leaves no `.app` behind.
- The `.app` launches from Finder (double-click) and from the command line;
  the main window renders with the native style.
- Native file dialogs pick a `.d` bundle / standalone channel; a sample
  conversion completes and the output opens/reveals correctly.
- Reader/writer paths load in the frozen bundle (no missing hidden import);
  each opted-in optional backend (`openaraw`, `rainbow`, `lzf`) imports and
  decodes a representative acquisition.
- `codesign --verify --deep --strict`, `spctl --assess`, notarization and
  stapling pass for any distributed artifact.
- The DMG mounts, installs by drag to `/Applications`, and the installed
  app launches.
- Minimum macOS version in `Info.plist` matches the resolved PySide6/Qt
  framework's deployment target.
- On a second Mac (or a clean VM), Gatekeeper behavior matches the signing
  status: approved for a signed/notarized release, blocked for ad-hoc.

Until these pass, the macOS artifact remains **unverified**, and support
statements should stay limited to "buildable configuration, pending
real-machine smoke test".
