# Third-party notices

agilent-raw's original source code is MIT licensed. Optional dependencies and
redistributed test fixtures retain their own licenses.

## OpenARaw (optional MassHunter acceleration backend)

- Project: https://github.com/Sigilweaver/OpenARaw
- Copyright 2026 Sigilweaver Holdings LLC
- License: Apache-2.0, https://www.apache.org/licenses/LICENSE-2.0
- agilent-raw uses the published Python API and does not copy or relicense its Rust code.

## rainbow-api (legacy and fallback decoding backend)

- Project: https://github.com/evanyeyeye/rainbow
- Authors: Evan Shi, Eugene Kwan and contributors
- License: LGPL-3.0-or-later, https://www.gnu.org/licenses/lgpl-3.0.html
- Used as an external dependency through its public Python API; not vendored into the MIT source tree.
- File-format behavior documented at https://rainbow-api.readthedocs.io/en/latest/agilent/ms.html informed independent interoperability tests and implementation.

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
- python-lzf 0.2.6 (`lzf` extra): BSD, https://github.com/teepark/python-lzf;
  installed distribution metadata declares `License: BSD` and the OSI BSD classifier.
- pymzml: MIT (current upstream; validation only), https://github.com/pymzml/pymzML
- pyteomics: Apache-2.0 (validation only), https://github.com/levitsky/pyteomics
- pyabf: MIT (validation only), https://github.com/swharden/pyABF

Validation-only dependencies are not required for the core reader API.
