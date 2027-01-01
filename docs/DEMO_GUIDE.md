# PS-06 rehearsal

Follow [Quickstart](QUICKSTART_HARDWARE.md). With the built app and active Python environment use one of these entry points from the root.

| Command | Purpose |
|---|---|
| `python -m prototype.server virtual` | Two seeded virtual USB devices and local scoring |
| `python -m prototype.server simulation` | Serve the existing UI and open the printed Amravati route manually |
| `python -m prototype.server replay --source virtual` | Read-only loop over the last locally stored summary history after a virtual run |
| `python -m prototype.server replay --source physical` | Same for prior local physical summaries, no serial access |
| `python -m prototype.demo` | Ten deterministic checks using temporary stores and no real I/O to boards |

The existing dashboard replay and original control plane remain available through the legacy README commands. The Live Prototype route is served by the prototype service, not a standalone Vite dev server. Existing login roles relate to simulations. The separate Service key controls prototype access. A viewer sees no serial controls. Only the local operator sees sensor traces.

## Presentation sequence

1. Enter the virtual operator key. Reset each latch and wait for ok. Start the motor, enable 1 and enable 2, waiting for an ACK and then the next sample after each approval.
2. Choose vibration in the industrial virtual lab. Inspect the warning and largest deviation. The warning alone does not stop a motor.
3. Approve Stop. Confirm off ACK, then verify the next mask. Restore normal.
4. Select peak for energy. Review the power warning, approve Shed 2 and check channel 1 remains enabled. Restore normal, then switch All off.
5. Run the deterministic rehearsal. With the uplink withheld it records three more local inferences. The separate partition test injects a transport failure.
6. Observe the accepted fresh summary after recovery. Reconnect the dashboard as viewer to inspect the privacy boundary and download a JSON report.
7. The runner checks duplicate ingest and unauthorized command rejection. The automated suite also covers stale tickets, nonce reuse and source mismatches.
8. Show the two-client synthetic energy FedAvg round. It uses the existing in-process implementation. The existing regression suite separately exercises Flower gRPC. No prototype samples join either federation.
9. Compare Rajkamal Chowk with and without the timing intervention. This reuses the existing civic simulator with identical seeds. Its queue improvement is modeled. Open Amravati Command Center for the full existing experience.
10. In virtual mode select failure or disconnect. Verify stale or latched state and that invalid readings disappear. Return to normal, inspect outputs, then explicitly reset. No automatic restart. Use only virtual faults.

If the application rejects an approval, refresh status and check the latch and enable masks. Never blindly repeat a start after lost contact. A new sync clears outputs. The report contains summary history and benchmark counters, excluding port, raw readings, trace arrays, credentials and nonces. The dashboard keeps at most 120 summaries per zone in memory.
