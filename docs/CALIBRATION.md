# Local calibration

1. Complete the unloaded acceptance checks in [Hardware setup](HARDWARE_SETUP.md). Keep a supervisor at the cutoff. Install `python -m pip install -r requirements-tracking.txt` in a separate training environment or use the full requirements for ONNX. No MLflow service is required.
2. Check the mounted MPU6050 at rest and under normal speed. Firmware uses ±2 g, 16384 counts/g, approximately 100 Hz, at least 80 samples per second and gravity-relative magnitude. Check sensor orientation, loose mounts and clipping. Compare tachometer readings with a reference at several normal speeds. Adjust TCRT5000 threshold, reject double pulses and use one mark per turn. Check DS18B20 against a reference after equilibration. Verify the shunt marking, polarity, idle offset and voltage/current against a meter under both normal loads. Resolve excessive bias in hardware or adjust conversion constants and rebuild before collecting data.
3. Review provisional firmware trips with the hardware lead. Industrial limits are 55 °C, 0.8 g RMS, 1.5 g peak and below 60 RPM after 2.2 s start allowance. INA219 bus must be 4.4–5.5 V with current at least −5 mA and below 500 mA. These values assume small bench loads. Never raise protection limits to hide a fault. Software is too slow for short-circuit protection.
4. Start physical mode. Confirm health mask 3 or 1 and reset to ok with outputs off. Record an epoch start **after** reset with `python -c "import time; print(time.time())"`. Collect a supervised normal session. Keep at least 60 valid one-second samples per output mask, preferably several minutes each. Industrial needs masks 0 and 1. Energy needs 0, 1, 2 and 3. Select states by explicit approvals, using All off between combinations. Keep normal supply, mounting and load conditions representative. Finish off, stop the service, and discard the interval if anything abnormal occurred.
5. In PowerShell enter the recorded epoch when prompted. Repeat per local zone.

```powershell
$since = Read-Host 'Start epoch'
python -m prototype.model train industrial --source physical --since $since
$version = Read-Host 'Reviewed candidate SHA-256'
python -m prototype.model approve industrial --source physical --version $version
```

On Linux use `read since` and `read version` with the same Python commands. For energy replace industrial with energy. Training reads only the matching local physical SQLite rows, checks frame bounds, quality and coverage, and writes aggregate model parameters. Review the candidate centers, scales and engineering limits with a second normal run. Approval changes a local pointer. Restart the service and verify the displayed version and normal alert rate. Retain the previous approved hash for rollback. Never label a bench alert a validated remaining-life estimate. No automatic promotion, retraining or actuation follows a prediction.
