# UrjaSetu Energy ESP32 raw-v1 firmware

This ESP-IDF project targets the ESP32 DOIT DevKit V1. It publishes INA219
telemetry only; it does not control relays, invoke Energy inference, or store
samples locally while MQTT is disconnected.

## Safety and measurement scope

- This wiring is for an isolated, low-voltage 5 V DC LED demonstration only.
  **Never connect the INA219 or this circuit to household AC mains.**
- The INA219 measures the current in one series measurement path. It does not
  independently measure two loads. To measure both LED loads together, place
  the INA219 in their shared supply path; a per-load measurement needs separate
  sensors.
- Calibration uses the common GY-219 0.1 ohm shunt, 100 uA/current LSB and
  2 mW/power LSB. The decoder accepts up to 6 V bus, 320 mV shunt, and 3.2 A.
  Verify the actual board's shunt value and current rating before energizing it.
- Relay state is read from external feedback on GPIO34 and GPIO35. A standard
  two-channel relay module generally exposes control inputs, not independent
  contact feedback. Supply isolated, externally conditioned status signals
  only if available. These GPIOs are input-only; do not connect them to relay
  coils, contact terminals, or 5 V logic. The inputs accept 0-3.3 V only.
  GPIO34/GPIO35 have no internal pull resistors: provide an external pull-down
  for active-high feedback or pull-up for active-low feedback so a disconnected
  signal reads inactive.
  The telemetry describes the feedback logic level, not proof of contact state.
- The firmware never writes to relay control pins and has no remote command
  subscription.

## Wiring

| ESP32 DOIT pin | Connection |
| --- | --- |
| 3V3 | INA219 logic supply (check the breakout board's voltage requirements) |
| GND | INA219 GND and common low-voltage supply reference |
| GPIO21 | INA219 SDA |
| GPIO22 | INA219 SCL |
| GPIO34 | Relay 1 external 3.3 V feedback input |
| GPIO35 | Relay 2 external 3.3 V feedback input |

Insert the INA219 shunt in series with the positive 5 V DC supply path as
required by its breakout. Keep the ESP32/INA219 logic supply within board
specifications. Relay feedback must be electrically isolated or otherwise
conditioned to 3.3 V-safe logic by suitable hardware; do not connect raw relay
contacts directly to ESP32 GPIO.

## Configuration and build

Use ESP-IDF 5.3 or newer with its MQTT component manager support. From this
directory, configure credentials and IDs locally:

```powershell
idf.py set-target esp32
idf.py menuconfig
```

In **UrjaSetu Energy Configuration**, set Wi-Fi SSID/password, broker URI
(`mqtt://...` or `mqtts://...`), optional MQTT username/password, and node/device
IDs. Defaults contain no credentials. Local `sdkconfig` is ignored by the
firmware project's `.gitignore`. Set the NTP server if needed. The default
feedback polarity is active-high; enable the active-low option only when the
external feedback circuit requires it.

Build and flash with the ESP32 connected:

```powershell
idf.py build
idf.py -p COM3 flash monitor
```

Replace `COM3` with the device's serial port. The first publish waits for UTC
clock synchronization. Capture timestamps are UTC ISO-8601 strings with a
timezone suffix.

## MQTT contract

The firmware publishes QoS 1 to
`urjasetu/energy/{node_id}/{device_id}/raw/v1`. The JSON keys and types match
`edge/energy_raw.py` exactly. INA219 I2C failures or out-of-range values set
`measurement_valid` to `false` and all four measurement fields to JSON `null`;
the firmware does not substitute zeros. Each boot uses a random 64-bit
hexadecimal boot ID and a uint32 sequence number. `is_simulated` is always
`false`.

When MQTT is disconnected, sampled observations are dropped and sequence
numbers continue; there is no firmware-side store-and-forward queue in this
phase.
