# Quickstart notebook

`notebooks/quickstart.ipynb` demonstrates the public reader and conversion APIs.
Its deterministic synthetic mode runs without proprietary acquisitions; real
measurement mode is opt-in and requires an authorized local fixture.

## Run

Install notebook and validation dependencies:

```bash
python -m pip install -e ".[notebook]"
```

Execute the notebook tests:

```bash
PYTHONPATH=src python -m pytest tests/test_notebook.py tests/test_notebook_acceptance.py -q
```

Re-execute in forced synthetic mode:

```bash
AGILENT_RAW_NOTEBOOK_SYNTHETIC=1 jupyter nbconvert \
  --to notebook --execute --inplace notebooks/quickstart.ipynb
```

## Real-data mode

Fetch the supported small fixtures only when authorized:

```bash
AGILENT_RAW_NOTEBOOK_FETCH=1 python scripts/fetch_rainbow_fixtures.py \
  --fixtures amber orange copper gold
```

The notebook labels output as synthetic or real. Missing data or a failed
opt-in download must never be presented as a successful real-acquisition run.

Generated mzML, text, ABF, and figure files belong in temporary or ignored
output directories. Real signal arrays and embedded real-data figures are not
committed. Fixture provenance and the data-license boundary are documented in
`NOTICE.md` and `docs/VALIDATION.md`.
