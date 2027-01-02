# UrjaSetu Industrial ESP32 firmware

ESP-IDF firmware for an ESP32 DOIT DevKit V1 with an MPU6050 GY-521, DS18B20,
and TCRT5000 LM393. The project sends raw vibration blocks to a local MQTT
broker. It does not publish to a cloud service and does not change the existing
Python telemetry schema.

## Hardware connections

| Device | ESP32 pin | Notes |
| --- | --- | --- |
| MPU6050 SDA | GPIO21 | I2C at 400 kHz |
| MPU6050 SCL | GPIO22 | I2C at 400 kHz |
| MPU6050 INT | GPIO27 | FIFO overflow interrupt |
| DS18B20 DATA | GPIO4 | External 4.7 kOhm pull-up to 3.3 V |
| TCRT5000 LM393 DO | GPIO26 | One reflective marker per revolution |

Tie MPU6050 AD0 low for the configured I2C address `0x68`.
Use a common signal ground. Verify the exact GY-521 revision: its regulator and
I2C pull-ups differ between boards. Keep SDA, SCL, INT, DS18B20 DATA, and TCRT
DO at 3.3 V; level-shift any module output that can rise to 5 V. The DS18B20
uses normal powered mode, not parasite power.

Power the DC motor from a separate supply through a driver rated for the
motor's voltage and stall current. Do not power it from an ESP32 pin or 3.3 V
rail. Join grounds at a suitable common point and use the driver's required
flyback/suppression components. The motor driver and motor ratings must be
checked before wiring.

## Acquisition behavior

- MPU6050: +/-4 g, DLPF_CFG=1, sample-rate divider 0 (1 kHz), accelerometer XYZ
  only in the sensor FIFO. Each XYZ frame is six bytes. The sensor FIFO is only
  1,024 bytes, so a high-priority task drains it every 5 ms into ESP32 RAM.
- The firmware makes two 1,024-sample buffers. One block is about 1.024 seconds
  and contains 6,144 raw bytes. MQTT serialization happens in a separate task.
- Samples remain signed, big-endian MPU6050 register counts in the FIFO and are
  emitted as little-endian signed 16-bit XYZ triples. At +/-4 g, the scale is
  8,192 counts/g. No vibration feature, kurtosis, spectrum, current, or power
  factor is fabricated here.
- `CONFIG_URJASETU_MPU_CALIBRATE_ON_BOOT` is off by default. If enabled, the
  motor must be stopped and the sensor must be rigidly mounted before boot;
  the driver calibrates offsets and removes gravity. With it off, blocks state
  explicitly that accelerometer calibration was not applied.
- DS18B20 conversion runs on its own task at roughly 1 Hz. A failed/stale
  reading is sent as `null` with `temperature_valid=false`.
- `temperature_age_ms` is measured by the ESP32 when block metadata is
  snapshotted, before the block is queued and published. The edge estimates a
  UTC measurement time as message receive time minus this age. Queue, broker,
  and network latency remain in that estimate, and firmware does not provide a
  synchronized UTC acquisition timestamp. `temp_slope` is therefore
  degrees Celsius per second against estimated times, not a precision
  acquisition-time slope.
- RPM is derived from the period between actual accepted TCRT edges, assuming
  one marker per revolution. No recent edge is reported as `null` with
  `rpm_valid=false`; it is not reported as a fabricated zero. No pulses alone
  cannot distinguish a stopped motor from a disconnected/poorly aligned sensor.
  `accepted_tach_pulses` counts edges observed by the software GPIO interrupt
  after its minimum-interval filter; it is not an independent hardware total
  and may omit edges if the MCU misses an interrupt.

### Loss and buffering

The two buffers provide bounded backlog, not lossless storage. If the broker is
offline or too slow while both buffers are occupied, the acquisition task
continues draining the sensor FIFO and explicitly counts samples/blocks it
cannot retain. `dropped_samples_total` counts known software-buffer and
publication losses. FIFO overflow and I2C read failures are reported separately
because the exact number lost inside the MPU6050 cannot be recovered; those
events also create block-sequence gaps. Buffers owned by the publisher are
never overwritten, and missing samples are never filled with placeholders.
Zero-loss operation across a prolonged outage requires persistent storage,
which this firmware does not implement.

## Build and configure

Use ESP-IDF **v5.5.2** with the ESP-IDF PowerShell/CMD environment enabled.
From this directory:

```powershell
idf.py set-target esp32
idf.py menuconfig
idf.py build
idf.py -p COM<n> flash monitor
```

In **UrjaSetu Industrial Configuration**, set the Wi-Fi SSID/password, a local
MQTT URI, broker username/password, node ID, and device ID. These values are
written to the local, ignored `sdkconfig` and must not be committed. They are
compiled into the firmware image; this demo does not implement runtime NVS
credential provisioning.

The MQTT URI is restricted in firmware to private IPv4 literals, preventing
accidental publication to a public/cloud hostname. TLS uses the ESP-IDF
certificate bundle by default. When using a private CA, the broker certificate
must also contain the configured private IP as an IP subject alternative name.
For a private/self-signed broker CA, enable **Use a custom MQTT CA**, place the
public CA PEM at `main/broker_ca.pem`, then rebuild. Never disable certificate
verification. A plain `mqtt://` connection is only appropriate for an
isolated-LAN development test.

The Component Manager resolves the versions listed in
`main/idf_component.yml`. With ESP-IDF v5.5.2 activated, run
`idf.py reconfigure` from this project directory to resolve dependencies and
generate `dependencies.lock`; inspect and commit that generated file to freeze
the exact resolution. Do not create the lockfile manually.
The MPU6050 driver is `esp-idf-lib/mpu6050` 2.1.12; MQTT, 1-Wire, and DS18B20
use the Espressif Registry components listed in the manifest.

## Local MQTT message

Topic:

```text
urjasetu/industrial/{node_id}/{device_id}/raw/v2
```

Messages use QoS 1 and a JSON envelope (`schema: industrial.raw.v2`) containing
the 16-hex-digit random boot ID, block sequence, estimated monotonic capture-start timestamp,
sample rate/count, axis order, range/scale, base64-encoded little-endian int16 XYZ samples,
temperature/RPM values and validity/age, hardware provenance, calibration
status, FIFO-overflow/read-failure counts, and dropped-sample/block totals.
`capture_start_mono_us_est` estimates the first sample time from the FIFO
occupancy observed at a drain and the configured 1 kHz sample period. It assumes
uniform sample spacing and estimates the sample phase as the midpoint of one
period; FIFO-count/I2C latency and task scheduling add uncertainty. It is not a
hardware acquisition timestamp. `accepted_tach_pulses` is only the software-
observed, filtered edge count, not an exact hardware total. Updated firmware
uses a 64-bit random boot ID (16 hexadecimal digits); the Python decoder accepts
legacy 32-bit IDs as well. QoS 1 can deliver duplicates; the edge node
de-duplicates identical payloads and records sequence gaps and monotonic-clock
resets. Sequence holes have a 2.5-second MQTT reorder grace; the edge runtime
finalizes expired holes even when no more blocks arrive and preserves pending
holes with the old session when a new boot ID arrives. Delayed blocks inside
the recovery window can fill holes, while later blocks are treated as stale.
Previously seen boot IDs are retained in the edge node's local SQLite database
without a fixed eviction limit; deleting or replacing that database removes
this protection. Sequence high-water marks and pending holes remain in memory,
so an edge-agent restart can lose unresolved gap state.

The Industrial Python edge node subscribes to this raw-v2 topic, validates the
envelope and sample encoding, and derives vibration statistics and spectral
features from the XYZ waveform. The estimated monotonic capture timestamp is
retained as metadata; the canonical edge reading uses the UTC receive time.
Temperature measurement times used by `temp_slope` are separately estimated
from edge receive time minus `temperature_age_ms`; that estimate is affected by
the time spent queued and by broker/network latency, and is not an exact
firmware measurement timestamp.
The existing `SensorReading` schema and simulator `/telemetry` ingestion remain
unchanged. Raw samples are used locally for inference and are not forwarded to
cloud services; only derived edge outputs are buffered or published. The exact
13-feature definitions, units, normalization, and training-data limitations are
documented in [the Industrial feature contract](../../docs/industrial_feature_contract.md).
