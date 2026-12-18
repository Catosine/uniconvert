# Contributing to UniConvert

Issues and focused pull requests are welcome. Please keep changes scoped and
include tests for new decoding, conversion, or error-handling behavior.

## Development setup

```bash
git clone https://github.com/Catosine/uniconvert.git
cd uniconvert
python -m pip install -e ".[dev,validation]"
PYTHONPATH=src python -m pytest tests/ -q
```

Use Python 3.10 or newer. Do not import optional backends at package import time;
missing optional dependencies must fail only when the corresponding feature is
used.

## Before submitting

1. Run the applicable unit and integration tests.
2. Run real-fixture tests only when you are authorized to use the acquisitions.
3. Build wheel and sdist for packaging changes and test them in fresh environments.
4. Update user and format-boundary documentation when behavior changes.
5. Keep generated outputs, credentials, local paths, and raw acquisitions out of Git.

For a decoder or format issue, include the acquisition family, relevant file
layout, expected and observed behavior, and a minimal synthetic or
redistribution-cleared reproduction. Do not attach proprietary acquisitions,
vendor binaries, credentials, or restricted patient/customer data.

## Scientific changes

Preserve source values unless a documented transformation is requested. State
units, quantization, resampling, backend selection, and known uncertainty
explicitly. Backend agreement alone must not be described as independent
instrument validation.

## Reporting security or sensitive-data issues

Do not post credentials, proprietary acquisitions, or sensitive data in public
issues. Contact the maintainers through the repository owner's private channel
and share only the minimum information needed to reproduce the concern.
