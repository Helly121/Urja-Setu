# USB protocol v1

Use 115200 baud 8N1, one UTF-8 JSON array per LF. The device speaks first at about 1 Hz. Wire and simulator use the same field order. Responses up to 256 bytes, compact commands under 128 bytes. Use decimal unsigned integers without leading zeroes, ASCII operations and no whitespace, BOM or CR. No credentials travel on the wire. Only the supervised local service should have OS access to the serial device. Identity is a zone and random boot session, not cryptographic hardware attestation. Provision one board per zone per deployment.

## Frames

```json
[1,"industrial",456,7,7000,0,1,3,"ok",[0.009,0.022,0,28.5]]
[1,"energy",789,9,9000,1,3,1,"ok",[5.0,110,550,0]]
```

| Index | Meaning |
|---|---|
| 0–1 | Version 1 and zone industrial or energy |
| 2–4 | uint32 boot ID, increasing sample sequence starting at 1, uptime ms |
| 5 | Last commanded output mask. Bit 0 motor or load 1, bit 1 load 2 |
| 6 | Physical enables with same bit assignment |
| 7 | Health bits. Industrial bit 0 MPU window valid, bit 1 DS18B20 valid. Energy bit 0 INA219 valid. RPM health inferred only during operation. |
| 8 | Safety latch ok, sensor, manual, timeout, stall, vibration, hot or current. Initial sensor latch requires reset even after sensors become healthy. |
| 9 | Industrial AC RMS of acceleration magnitude in g, peak absolute departure from 1 g, RPM, °C. Energy bus V, signed mA, mW, zero reserved. Invalid channels may hold previous readings. |

Health, latch and host sequence gaps are quality flags. Invalid health suppresses inference. Parse errors, nonfinite values, mismatched identity, invalid masks, stale sequence and ACK loss disconnect the worker. A new connection must sync again. Restart boards during planned maintenance before the uint32 millisecond counter wraps at about 49 days.

## Transaction

```json
[1,"industrial",456,7,"sync"]
[1,"industrial",456,7,"ack",0]
```

The command echoes version, zone, boot and latest sequence. The board accepts one scoped ticket per sample for under 900 ms. The reply echoes those identifiers, result and post-command mask. Other results are unsafe, expired, offline, unsupported and scope. Malformed input may receive no reply. The host waits up to 400 ms. Never retry a start automatically. ACK confirms a requested GPIO state, not contact closure, current flow or rotation.

| Operation | Effect |
|---|---|
| sync | Clear all outputs and establish link without clearing latch |
| ping | Refresh communication watchdog |
| reset | Clear latch only with outputs off and current sensor conditions safe |
| on1 / on2 | Set one enabled bit when safe. on2 only on energy |
| off | Clear all bits |
| shed | Energy only, clear bit 1 |

The host schedules one operation per sample. It uses monotonic elapsed time for local deadlines and wall time for recorded timestamps. Challenges refresh every four seconds. The previous challenge remains eligible only within its original expiry and unchanged board state. One use consumes both challenges. Manual approval consumes a per-zone random challenge valid at most six seconds. Require a fresh sample (1.6 s), matching service source and exact operation. A queued request expires after 1.6 s or on a gap, disconnect or reboot. Firmware stops on enable loss, unsafe sensor readings or 3 s without a successful transaction. ESP32 task watchdog requested at 5 s. The host attempts off on graceful shutdown. Use the cutoff if there is any doubt. Trips latch off until manual reset followed by a separate start. The virtual delay scenario discards a late reply. Other mock faults are exercised without USB.

## HTTP boundary

Use Authorization Bearer headers. GET /prototype/status and /prototype/metrics require viewer or local operator. Only local operator sees frame details, port, nonce, training history and ACK. POST /prototype/command accepts exactly zone, source, nonce, op and approved (boolean true). Pending means queued. POST /prototype/scenario takes zone, scene and optional seconds (0, 10, 30 or 60) only in virtual mode. A timer restores normal input without changing a latch or sending any actuator command. Credentials are independent of simulation JWTs. Operator permission applies to all ports explicitly attached to that process. Use separate processes or laptops for separate operators.

Only the central instance accepts POST /prototype/ingest over verified HTTPS with a source-specific, zone-specific bearer key. Summary fields are zone, source, ts (Unix ms), state, rule, prediction, reason, severity, drift, version and p95. Strict typed allowlist, 1024-byte body cap, ±5 s clock window and persistent per-zone increasing timestamps. Invalid payloads get generic errors. Central storage contains summaries only. The allowlist assumes a trusted edge producer and cannot prove that an authorized malicious producer never encodes information inside legitimate values. A stolen key requires rotation.

## Two-zone review and diagnostics

- POST /prototype/review accepts exactly zone, source, nonce, decision and answer (approve or decline). The server chooses the action. A warning with live outputs can suggest motor off, energy shed when channel 2 is on, or all off otherwise. No recommendation can start a device. A decline applies to the current warning episode. Changing the output mask, losing the link or clearing the warning ends that episode.
- The next valid sample compares output bits against the ACK. A match confirms telemetry consistency only. Verify mechanical rotation and current separately. The local event list is bounded to 50 entries per zone. GET /prototype/integrity verifies local log chains without returning their contents. It cannot establish physical behavior or protect against an administrator rewriting the entire chain.
- POST /prototype/experiment accepts only zone and kind (benchmark or federation). It runs synthetic jobs only for virtual operators. Experiment and review requests reject alternate payloads, stale reviews and unauthorized roles. GET /prototype/status exposes the permitted field names, counters and local diagnostic categories. No raw exception or serial payload is placed in the audit log.
