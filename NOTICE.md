# Third-party notices

uniconvert's original source code is MIT licensed. Optional dependencies and
redistributed test fixtures retain their own licenses.

## OpenARaw (optional MassHunter acceleration backend)

- Project: https://github.com/Sigilweaver/OpenARaw
- Copyright 2026 Sigilweaver Holdings LLC
- License: Apache-2.0, https://www.apache.org/licenses/LICENSE-2.0
- uniconvert uses the published Python API and does not copy or relicense its Rust code.

## rainbow-api (legacy and fallback decoding backend)

- Project: https://github.com/evanyeyeye/rainbow
- Authors: Evan Shi, Eugene Kwan and contributors
- License: LGPL-3.0-or-later, https://www.gnu.org/licenses/lgpl-3.0.html
- Used as an external dependency through its public Python API; not vendored into the MIT source tree.
- File-format behavior documented at https://rainbow-api.readthedocs.io/en/latest/agilent/ms.html informed independent interoperability tests and implementation.

## PySide6-Essentials / shiboken6 (optional `ui` extra, desktop interface)

- Project: https://pyside.org ; repository: https://code.qt.io/cgit/pyside/pyside-setup.git/
- Used version audited locally: PySide6-Essentials 6.12.1, shiboken6 6.12.1.
- License: `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`, as declared in the
  installed wheel's distribution metadata (`License-Expression`). The dist-info
  carries METADATA/RECORD only; no standalone Qt license text file is bundled in
  this source checkout.
- UniConvert imports the binding through its public Python API and does not
  vendor or modify Qt/PySide sources. On any public redistribution that ships
  these components (including a frozen bundle), retain the notices and meet the
  applicable LGPL relinking/update provisions; see `docs/RELEASE.md`.

## Real `.D` test fixtures

Unmodified local validation fixtures under `tests/fixtures/` come from the
rainbow-api public test corpus. The upstream source code is LGPL-3.0-or-later,
but no separate license grant for the fixture **data** was found; source-code
licensing is not automatically evidence of data redistribution permission.
These copies require redistribution review before a public release. See
`tests/fixtures/README.md` for provenance. No Agilent proprietary DLL, SDK,
executable, or vendor binary blob is included.

## Runtime and validation libraries

- NumPy: BSD-3-Clause, https://github.com/numpy/numpy
- filelock 4.3.3: MIT (per wheel `License-Expression`), cross-platform advisory lock for the atomic output path. Source: https://github.com/tox-dev/filelock
- python-lzf 0.2.6 (`lzf` extra): BSD, https://github.com/teepark/python-lzf;
  installed distribution metadata declares `License: BSD` and the OSI BSD classifier.
- pymzml: MIT (current upstream; validation only), https://github.com/pymzml/pymzML
- pyteomics: Apache-2.0 (validation only), https://github.com/levitsky/pyteomics
- pyabf: MIT (validation only), https://github.com/swharden/pyABF
- psims 1.4.0: Apache-2.0 (validation only; supplies the PSI controlled-vocabulary layer that pyteomics requires to parse mzML), https://github.com/mobiusklein/psims. Its own transitive dependencies (lxml, six, SQLAlchemy, NumPy) retain their upstream licenses.

### psims transitive dependencies (validation only)

Licenses below were read from each installed distribution's bundled LICENSE file and wheel metadata during an offline audit; they describe the audited local snapshot and should be re-confirmed against the clean resolver install.

- lxml 6.1.3: BSD-3-Clause (Infrae). Portions derived from CPython ElementTree / `xml.etree` and `difflib` are under the PSF-2.0 license; the bundled `test.py` test runner is GPL and is not part of the runtime wheel. https://lxml.de/
- six 1.17.0: MIT. https://github.com/benjaminp/six
- SQLAlchemy 2.1.10: MIT (per bundled LICENSE; the wheel METADATA omits the license field). https://www.sqlalchemy.org
- typing-extensions 4.16.0: PSF-2.0 (bundled PSF license text; runtime dependency of SQLAlchemy in the psims chain). https://github.com/python/typing_extensions

### pymzml transitive dependency (validation only)

- regex 2026.12.10: additions and alterations are Apache-2.0; the regex core is derived from the CPython `re` module, originally under the CNRI Python 1.6 license (per bundled LICENSE.txt; wheel METADATA omits the license field). https://github.com/mrabarnett/mrab-regex

### pyabf transitive dependency: matplotlib and its stack (validation only)

- matplotlib 3.11.0: Python Software Foundation License (OSI PSF classifier; matplotlib license agreement). The distribution bundles third-party components that retain their own notices: SIL OFL-1.1 fonts (AMS/Stix/DejaVu/Last Resort etc.), Qhull, FreeType (FreeType License or GPL-2.0-or-later, dual), HarfBuzz (MIT-Modern-Variant), libraqm (MIT), ColorBrewer and SheenBidi (Apache-2.0), Solarized (MIT), JSXTools resize observer (CC0-1.0), Yorick colormaps (BSD-style). https://matplotlib.org
- matplotlib's own transitive stack, as audited in the offline snapshot: contourpy 1.3.3 (BSD-3-Clause), cycler 0.12.1 (BSD-3-Clause), fonttools 4.68.0 (MIT; OFL test fonts listed in its external license file), kiwisolver 1.5.1 (Modified BSD-3-Clause), pillow 13.0.0 (MIT-CMU, HPND-family PIL license), packaging 26.3 (Apache-2.0 OR BSD-2-Clause, dual), pyparsing 3.3.3 (MIT), python-dateutil 4.0.0 (Apache-2.0), tzdata 2026.6 (Apache-2.0).

Validation-only dependencies are not required for the core reader API.
