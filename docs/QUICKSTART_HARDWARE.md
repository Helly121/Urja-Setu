# Quickstart · Python 3.11, Node 22.12+ or 24

Run from the repository root. Install once with internet or a prepared package cache. Keep the Python environment active. No broker, cloud, router, MLflow or GPU is needed for local use.

PowerShell

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-prototype.txt
npm ci
npm run prototype
```

Linux

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-prototype.txt
npm ci
npm run prototype
```

Use an installed Python 3.11 executable in place of the Windows launcher if needed. Open [Live Prototype](http://127.0.0.1:8765/#/live-prototype). The same FastAPI process serves the built bundle. Paste the contents of the indicated local key file into Service key. In PowerShell use `Get-Content .prototype/virtual-operator.key`, on Linux `cat .prototype/virtual-operator.key`. Treat keys as passwords. Viewer access uses `.prototype/viewer.key`. Local controls require the separate operator credential even when the simulation UI says admin. Never paste keys into chat, URLs or tickets. Protect the directory with per-user permissions. Closing a tab only disconnects the view. Stop outputs before exiting the service.

## Wi-Fi with a local hotspot

Follow [wireless setup](WIFI_SETUP.md) for both laptops. Flash `industrial_wifi` and `energy_wifi` and provision each board once over USB with the local laptop IP and its own ID. Start each edge with `python -m prototype.server physical --industrial wifi:motor-01` or `python -m prototype.server physical --energy wifi:loads-01` using the provisioned ID. Run `npm run prototype:wifi` to exercise both links on loopback without boards.

## Firmware and local USB

Read [bench safety](HARDWARE_SETUP.md) first. Disconnect load power. Install PlatformIO in a **separate** Python environment. In PowerShell use the following commands.

```powershell
python -m venv .pioenv
.\.pioenv\Scripts\python -m pip install platformio==6.1.18
.\.pioenv\Scripts\python -m platformio run -d firmware
python -m prototype.server ports
.\.pioenv\Scripts\python -m platformio run -d firmware -e industrial -t upload --upload-port COM5
.\.pioenv\Scripts\python -m platformio run -d firmware -e energy -t upload --upload-port COM6
python -m prototype.server physical --industrial COM5 --energy COM6
```

On Linux substitute `.pioenv/bin/python` and the actual paths such as `/dev/ttyUSB0` and `/dev/ttyUSB1`. Allow your account serial access according to distro policy. Identify one board at a time by unplugging USB with load power isolated. Use a data cable and appropriate CP210x/CH340 driver. Close serial monitors. Hold BOOT during upload connection if required. If the dashboard is absent run `npm run build`. Wrong zone, busy port, boot noise or missing sensors can leave a board offline or latched. Verify wiring and the flashed environment, then reconnect and explicitly reset. No fallback to virtual devices. The service accepts either zone alone. Use `.prototype/physical-operator.key` locally. Complete [calibration](CALIBRATION.md).

## Three laptops on an existing trusted LAN

Example central address 192.168.1.20. Use synchronized clocks within 1 s and restrict inbound TCP 8765 to the two edge hosts and approved viewers. Use a LAN certificate trusted by the browser with the correct IP SAN. For a short-lived test certificate the following generator prints its fingerprint. Trust only that exact certificate via an appropriate local trust mechanism or use a locally managed CA. Never bypass browser warnings.

```bash
python -m prototype.certificate 192.168.1.20
python -m prototype.server central --source physical --cert .prototype/dashboard.crt --key .prototype/dashboard.key
```

Transfer the verified public dashboard.crt and only the matching generated `.prototype/physical-industrial.key` or `.prototype/physical-energy.key` securely to the same paths on that edge before first launch. Keep dashboard.key on the central host. If using a managed CA pass its CA bundle to --ca. Each laptop needs its own build. Run one line per edge.

```bash
python -m prototype.server physical --industrial COM5 --central https://192.168.1.20:8765 --ca .prototype/dashboard.crt
python -m prototype.server physical --energy COM6 --central https://192.168.1.20:8765 --ca .prototype/dashboard.crt
```

Open https://192.168.1.20:8765/#/live-prototype with the central viewer key. No remote control route accepts operations on this service. Transfer keys through a secure channel and rotate by replacing both copies while stopped. Environment overrides include URJA_VIEWER, URJA_PHYSICAL_OPERATOR, URJA_PHYSICAL_INDUSTRIAL and URJA_PHYSICAL_ENERGY. Use separate random keys of at least 32 characters. The central service accepts only the configured source and zone per credential. On partition the local worker keeps sampling and enforcing interlocks. Only the latest fresh snapshot is synchronized on recovery. Check clock skew, certificate expiry, firewall and zone key if the error counter rises. Store raw data only on its own edge. Do not sync the workspace runtime directory.
