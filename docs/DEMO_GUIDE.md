# PS-06 rehearsal

Follow [Quickstart](QUICKSTART_HARDWARE.md). With the built app and active Python environment use one of these entry points from the root.

| Command | Purpose |
|---|---|
| `python -m prototype.server virtual` | Two seeded virtual devices and local scoring |
| `python -m prototype.server virtual --virtual-wifi` | Two virtual Wi-Fi devices using mutual TLS on loopback. Inspect ACK RTT in Devices and try disconnect and recovery in Scenario lab |
| `python -m prototype.server simulation` | Serve the existing UI and open the printed Amravati route manually |
| `python -m prototype.server replay --source virtual` | Read-only loop over the last locally stored summary history after a virtual run |
| `python -m prototype.server replay --source physical` | Same for prior local physical summaries, no serial access |
| `python -m prototype.demo` | Ten deterministic checks using temporary stores and no real I/O to boards |

The existing dashboard replay and original control plane remain available through the legacy README commands. The Live Prototype route is served by the prototype service, not a standalone Vite dev server. Existing login roles relate to simulations. The separate Service key controls prototype access. A viewer sees no serial controls. Only the local operator sees sensor traces.

## Presentation sequence

1. Enter the virtual operator key. Reset each latch and wait for ok. Start the motor, enable 1 and enable 2, waiting for an ACK and then the next sample after each approval.
2. In Scenario lab choose 30 seconds and select Industrial → vibration. Inspect the warning in Digital twin. Select the vibration chip to inspect the trace. Expand Feature contributions to see which deviation is largest.
3. Open Decisions, review the recommended stop and approve it. Confirm the off ACK and subsequent telemetry match. Restore normal. Decline is also available. It records the choice without switching outputs.
4. Select Energy → peak in Scenario lab. In Decisions approve shedding load 2. Check the ACK and confirm load 1 stays enabled. Restore normal and use All off.
5. Run the deterministic rehearsal. With the uplink withheld it records three more local inferences. The separate partition test injects a transport failure.
6. Observe the accepted fresh summary after recovery. In Privacy verify the local audit chains and inspect the summary field list. In Devices inspect queue depth, sample gaps and reconnects.
7. The runner checks duplicate ingest and unauthorized command rejection. The automated suite also covers stale tickets, nonce reuse and source mismatches.
8. In Models & FL run separate industrial and energy FedAvg experiments with three same-domain clients each. Reports runs held-out synthetic benchmarks and exports JSON and CSV. The CLI demo runs one energy round. The regression suite separately exercises Flower gRPC.
9. Only in the virtual lab, enable the two loads and choose overcurrent. Verify both outputs latch off. Wait for the timer or restore normal manually and reset. Check that loads remain off.
10. In virtual mode select failure or disconnect. Verify stale or latched state and that invalid readings disappear. Return to normal, inspect outputs, then explicitly reset. No automatic restart. Use only virtual faults. Disconnect the view and connect as viewer to check that no controls or raw traces are visible.

If the application rejects an approval, refresh status and check the latch and enable masks. Never blindly repeat a start after lost contact. A new sync clears outputs. The report contains summary history and benchmark counters, excluding port, raw readings, trace arrays, credentials and nonces. The dashboard keeps at most 120 summaries per zone in memory.
