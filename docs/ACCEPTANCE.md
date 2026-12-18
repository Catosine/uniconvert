# Acceptance guide

This page is the durable checklist for reviewing a UniConvert checkout. It is
not a point-in-time test log. Version-specific results belong in the commit,
Actions run, and release notes for the artifact being reviewed.

## Public-source checks

```bash
PYTHONPATH=src python -m pytest tests/ -q -m "not external and not slow"
python -m build
```

The first command exercises the public checkout without external acquisitions.
The second must produce both a wheel and an sdist. Install each in a fresh
virtual environment and verify `import uniconvert`, the distribution metadata,
`python -m uniconvert --help`, and the `uniconvert` console script.

## Real-acquisition checks

External samples are opt-in and are never replaced by synthetic fixtures in a
claimed real-data run. Configure `AGILENT_RAW_SAMPLE_ROOT` or per-sample paths,
then run the relevant reader, registry, conversion, and independent-readback
checks described in `docs/VALIDATION.md`. Large-corpus tests remain explicitly
opt-in.

## Platform evidence

A workflow matrix only defines intended coverage. A Linux or macOS claim for a
particular commit requires the corresponding hosted Actions job to complete
successfully. Local clean-clone tests are useful supporting evidence but do not
prove a hosted runner passed.

## Release gates

- distribution, import package, and CLI are consistently named `uniconvert`;
- no credentials, restricted acquisitions, generated signals, or local logs are
  committed;
- source provenance, third-party notices, and the B34 fixture-data license
  boundary remain intact;
- scientific transformations and unsupported acquisition variants are stated
  explicitly;
- the exact commit and its Actions result are recorded for a release decision.

Use the repository's Actions tab for hosted status and `docs/RELEASE.md` for the
build and release procedure.
