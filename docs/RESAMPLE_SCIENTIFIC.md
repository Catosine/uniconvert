# ABF resampling and quantization contract

ABF1 export is chromatographic and **lossy**. UniConvert writes signed-int16
traces with a JSON sidecar describing scaling, clipping, quantization, time-grid
handling, and source provenance. ABF is not a container for m/z spectra.

## Strict mode

By default, channels must have compatible, finite, strictly increasing uniform
time grids. Empty, single-point, duplicated, descending, non-finite, mismatched,
or non-uniform inputs are rejected rather than silently repaired. No
interpolation is performed unless explicitly requested.

## Explicit resampling

With `resample=True`, the caller must provide a valid target sampling rate,
point count, or both. UniConvert uses linear interpolation and records that
transformation in the sidecar. Values outside a channel's source span use
endpoint holding and are marked as such. Resampling does not make a corrupt
source grid valid.

The output records whether the target oversamples the source, per-channel
clipping counts, maximum quantization error, near-zero rounding counts, and the
source/target grid information.

## Atomic output and provenance

The ABF file and JSON sidecar are promoted as a pair. A writer or final-promotion
failure cleans or rolls back staged outputs so an orphan sidecar is not left
behind. The promoted sidecar and ABF header refer to final filenames, not staged
partial names.

## Validation

```bash
PYTHONPATH=src python -m pytest tests/test_resample_scientific.py tests/test_abf_writer.py -q
```

The tests independently decode the multiplexed int16 layout, compare explicit
resampling against `numpy.interp`, check pyabf readback within quantization
bounds, and exercise failure cleanup and sidecar pairing. These checks establish
software-contract compliance, not instrument-independent scientific truth.
