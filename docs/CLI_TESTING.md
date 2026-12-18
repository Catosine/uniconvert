# CLI guide and testing

## Commands

```bash
uniconvert info path/to/sample.D
uniconvert formats
uniconvert convert path/to/sample.D sample.mzml --progress
uniconvert convert path/to/sample.D sample.mgf
```

Registered writer identifiers are `mzml`, `ms1`, `ms2`, `mgf`, `msp`, `csv`,
and `abf`. Format-specific limits are documented in `docs/FORMAT_SUPPORT.md`.

The module entry point is equivalent:

```bash
python -m uniconvert --help
```

`convert` infers the writer from the output extension unless `--format` is
provided. Existing outputs are protected unless `--overwrite` is explicit.
Reader and writer options use `KEY=VALUE` syntax; see `uniconvert convert --help`
for the installed version's complete options.

## Output and exit codes

Diagnostics and progress go to stderr. Successful command summaries go to
stdout. A failed conversion must not create a final output or leave a partial
file.

| Code | Meaning |
| --- | --- |
| 0 | Success |
| 2 | Command-line usage error |
| 3 | Output exists and overwrite was not authorized |
| 4 | Unsupported input or output format |
| 5 | Missing optional dependency |
| 6 | Invalid, truncated, or inconsistent data |
| 7 | Input path does not exist |
| 130 | Interrupted |

## Tests

```bash
PYTHONPATH=src python -m pytest tests/test_cli.py tests/test_cli_e2e.py -q
```

CLI tests cover help, format discovery, metadata, conversion orchestration,
option parsing, stdout/stderr separation, exit-code mapping, overwrite
protection, partial-file cleanup, and both console and module entry points.
Reader numerical correctness and writer format semantics are covered by their
own test modules rather than mocked CLI tests.

The isolated package smoke test also installs the built wheel in a fresh virtual
environment before invoking the CLI; see `docs/RELEASE.md`.
