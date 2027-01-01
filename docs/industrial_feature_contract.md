# Industrial 13-Feature Contract

This is the hardware-compatible Industrial model input contract. Its ordered
feature names are defined by `edge/industrial_contract.py` and shared with the
model registry.

## Input and window semantics

Each complete raw-v2 block contains 1,024 interleaved XYZ signed 16-bit samples
at 1,000 samples/second. Convert counts to acceleration in g by dividing by
8,192. For time-domain statistics, subtract each axis's block mean before
calculation. This removes block DC; it is not a 1 Hz high-pass filter.

The edge feature window aggregates complete blocks independently. Means below
are arithmetic means across valid blocks or sensor readings; peak is the
maximum across blocks. Temperature time is estimated as UTC edge receive time
minus the firmware-reported sensor age. The firmware snapshots that age before
the block is queued and published, so this estimate includes subsequent queue,
broker, and network latency; it is not an exact acquisition timestamp or
synchronized firmware UTC. `temp_slope` is calculated in degrees Celsius per
second against these estimated times. Feature values are `float32` and remain
in the order below.

| Index | Feature | Calculation and physical meaning | Unit and normalization |
|---:|---|---|---|
| 0 | `vib_mean_norm` | Mean block three-axis AC RMS: `sqrt(mean_n(sum_xyz(a_centered^2)))` | Dimensionless; divide g by 2.0 g |
| 1 | `vib_std_norm` | Mean block pooled XYZ standard deviation: `sqrt(mean_xyz(mean_n(a_centered^2)))` | Dimensionless; divide g by 2.0 g |
| 2 | `vib_max_norm` | Maximum across blocks of `max_n(norm_xyz(a_centered))` | Dimensionless; divide g by 2.0 g |
| 3 | `kurt_mean_norm` | Mean block Pearson kurtosis, where each block kurtosis is the mean across nonzero-variance axes of `mean(x^4) / mean(x^2)^2` | Dimensionless; divide by 3.0. Undefined kurtosis contributes a dropout and is omitted; if all are undefined, output 0 |
| 4 | `temp_mean_norm` | Mean valid DS18B20 reading | Dimensionless; divide degC by 55 degC |
| 5 | `temp_slope` | Least-squares slope of valid temperature readings against their estimated measurement times | degC/second; no normalization; elapsed time uses seconds |
| 6 | `rpm_mean_norm` | Mean valid TCRT5000 RPM reading | Dimensionless; divide RPM by 1,600 RPM |
| 7 | `dropout_frac` | Invalid received blocks plus missing sequence blocks divided by expected blocks | Fraction from 0 to 1 |
| 8 | `vib_x_temp` | `vib_mean_norm * temp_mean_norm` | Dimensionless |
| 9 | `spectral_energy` | `log1p(band_mean_square_g2 / 4.0)` from the three-axis 5-150 Hz Hann-windowed spectrum | Dimensionless, normalized to (2.0 g)^2 |
| 10 | `dom_bin_ratio` | Mean dominant frequency within 5-150 Hz divided by 150 Hz | Fraction from 0 to 1 |
| 11 | `high_freq_ratio` | Mean 75-150 Hz power divided by 5-150 Hz power | Fraction from 0 to 1 |
| 12 | `spectral_entropy` | Mean normalized Shannon entropy of 5-150 Hz bin powers: `-sum(p*ln(p))/ln(number_of_in-band-bins)` | Fraction from 0 to 1 |

The spectral periodogram uses a Hann window and one-sided power. Frequency bins
outside the inclusive 5-150 Hz band do not contribute to features 9-12.

For dropout accounting, a received block is invalid if required vibration
statistics or kurtosis are unavailable, temperature or RPM is invalid, or the
reading is otherwise marked missing. A block with one or more invalid channels
counts once. Each detected sequence gap adds the number of missing blocks to
both the dropout count and expected-block denominator. Missing temperature or
RPM feature values are zero in the fixed-width vector, with the dropout feature
indicating that they were unavailable; no sensor metric is synthesized.
Sequence holes remain provisional for a 2.5-second MQTT reorder grace. The
runtime finalizes expired holes even if the stream stops, attaching their count
to the last real block in that session's window. On a boot change, the previous
session remains recoverable for 2.5 seconds after the transition; unresolved
holes are then finalized in that old session. Delayed blocks inside the
applicable recovery window can fill holes. Blocks arriving after finalization
are treated as stale and cannot revise already-emitted outputs. This finite
grace bounds recovery and cannot distinguish a packet delayed beyond the grace
from one that was permanently lost.

Seen firmware boot IDs are retained in the edge node's local SQLite database
without a fixed history limit. This prevents an ID from becoming a new session
merely because a small in-memory retired-ID cache evicted it. Clearing or
replacing that database loses this history; the random boot-ID protocol has no
ordering information to distinguish an unrecorded old ID from a genuine new
one. The database does not persist the active sequence high-water mark or
pending gaps, so an edge-agent restart can lose unresolved gap state. Persisting
that state safely would require an atomic checkpoint tied to the received
blocks; protocol-level monotonic boot generations and acknowledgments would
provide stronger recovery guarantees.

## Inference-unavailable operation

If neither versioned 13-input Industrial ONNX model is present, the Industrial
edge agent still connects to MQTT, validates raw-v2 blocks, extracts the
13-feature vector, and stores observations in the local
`industrial_pending_observations` SQLite table. Heartbeats report
`inference_status="unavailable"`; no `EdgeOutput`, prediction, score, RUL,
or training label is generated. A later compatible model can be activated
through the existing model-update path, but previously stored observations are
not automatically replayed into inference. They remain pending until an
explicit replay/retention workflow is defined.

## Training-data compatibility

The existing Industrial simulator creates scalar vibration and kurtosis values
at one-minute intervals. It has no XYZ waveform and cannot produce hardware-
compatible vibration standard deviation, vector peak, or 5-150 Hz spectral
features. Its scalar FFT is not a substitute for a waveform FFT. Its data is
retained only for explicitly simulation-only demonstrations and is rejected by
the hardware training path.

Hardware-compatible training requires labeled windows of measured raw-v2 XYZ
blocks with synchronized temperature and RPM. The training feature builder
uses the same edge extractor. Fault labels must come from verified inspections
or controlled, documented fault experiments; RUL labels require recorded
time-to-failure/maintenance data. No waveform or physical label is fabricated
by the current repository.
