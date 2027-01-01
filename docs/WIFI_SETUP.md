# Local Wi-Fi for Industrial and Energy

Each ESP32 initiates a mutually authenticated TLS connection to its own edge laptop. A laptop may also host both zones. No router, internet, MQTT broker, DNS or time server is needed during operation. The edge web app remains on loopback. Only derived summaries can travel onward to the optional central service.

## Test without boards

Install the [prototype dependencies](QUICKSTART_HARDWARE.md) and run `npm run prototype:wifi`. After the first build use `python -m prototype.server virtual --virtual-wifi`. Open [Live Prototype](http://127.0.0.1:8765/#/live-prototype) and use the local `.prototype/virtual-operator.key`. Expect two **Virtual Wi-Fi** badges. These peers use real TLS sockets on loopback, fresh temporary certificates and synthetic sensor values. They cannot open a physical profile. No hotspot is required for this test.

In Devices check ACK RTT, p95 and reconnects. In Scenario lab interrupt one virtual board, then restore normal input. The other zone should keep updating. Expect a fresh sync with the affected outputs off and a latched fault. Recovery requires operator review, reset and a separate approved start. Never reproduce simulated electrical faults on real equipment.

## Prepare the private hotspot

1. Use a dedicated WPA2-Personal 2.4 GHz hotspot with a strong unique passphrase. A phone hotspot with mobile data disabled or a laptop access point that supports offline operation works. Keep it awake. Disable guest/client isolation for the trusted devices only. If clients cannot reach each other, use an edge laptop as the hotspot host or choose a hotspot that permits peer connections.
2. Join both edge laptops. On Windows use `ipconfig`, on Linux `ip -4 addr`. Choose the laptop address on this network, not the gateway, a VPN or localhost. Reserve stable addresses when available. The examples use 192.168.43.10 for Industrial and 192.168.43.11 for Energy. Replace them with actual addresses. A single laptop uses its own address for both.
3. Allow inbound TCP 9443 on the Industrial laptop and TCP 9444 on the Energy laptop only from the trusted hotspot, preferably the assigned board addresses. The listener binds only the provisioned address. Keep the operator HTTP service on 127.0.0.1. Do not forward these ports to the internet.
4. Check laptop date and time before pairing. Install packages and PlatformIO dependencies ahead of time or use an offline cache. Build the frontend once per laptop with `npm ci` and `npm run build`. Use the Python 3.11 environment and separate PlatformIO environment from the [quickstart](QUICKSTART_HARDWARE.md).

## Flash and pair once using a trusted USB data cable

Read [hardware safety and wiring](HARDWARE_SETUP.md). Keep both load supplies disconnected. Work with one board at a time. Use `python -m prototype.server ports` to find the USB bridge and close other serial programs. Upload the matching Wi-Fi target on the corresponding laptop. Run from the repository root.

**Industrial laptop, Windows PowerShell**

```powershell
.\.pioenv\Scripts\python -m platformio run -d firmware -e industrial_wifi -t upload --upload-port COM5
python -m prototype.provision industrial motor-01 --ip 192.168.43.10 --serial COM5
python -m prototype.server physical --industrial wifi:motor-01
```

**Energy laptop, Windows PowerShell**

```powershell
.\.pioenv\Scripts\python -m platformio run -d firmware -e energy_wifi -t upload --upload-port COM6
python -m prototype.provision energy loads-01 --ip 192.168.43.11 --serial COM6
python -m prototype.server physical --energy wifi:loads-01
```

**Linux equivalents** on the respective laptops

```sh
.pioenv/bin/python -m platformio run -d firmware -e industrial_wifi -t upload --upload-port /dev/ttyUSB0
python -m prototype.provision industrial motor-01 --ip 192.168.43.10 --serial /dev/ttyUSB0
python -m prototype.server physical --industrial wifi:motor-01

.pioenv/bin/python -m platformio run -d firmware -e energy_wifi -t upload --upload-port /dev/ttyUSB1
python -m prototype.provision energy loads-01 --ip 192.168.43.11 --serial /dev/ttyUSB1
python -m prototype.server physical --energy wifi:loads-01
```

Choose distinct device IDs using lowercase letters, digits and hyphens, up to 31 characters. Provisioning prompts for the SSID and a hidden passphrase in an interactive terminal. Use 1–32 SSID bytes and 8–63 passphrase bytes. Optional `--port` on the provisioning command changes the board TCP port. The service reads this automatically. Its own `--port` option controls the web UI only.

After confirmation, isolate power before changing cables. Power the board independently using the supported USB power input with a suitable supply. No laptop data cable is needed after pairing. Maintain the independent load supply, grounds and hardwired cutoff as documented. Wi-Fi firmware ignores serial actuator commands. The USB targets remain available for wired installations.

## Select the transport at startup

With both profiles provisioned on the same laptop using its own address, run one process.

```sh
python -m prototype.server physical --industrial wifi:motor-01 --energy wifi:loads-01
```

A COM or /dev path selects the original USB target for that zone. A mixed setup can use `--industrial wifi:motor-01 --energy COM6` with the Energy USB image. Changing firmware transport requires reflashing with loads isolated. No automatic USB, Wi-Fi or mock fallback occurs. For three laptops follow [central deployment](QUICKSTART_HARDWARE.md#three-laptops-on-an-existing-trusted-lan) using the actual hotspot IPs and replacing each COM argument with its wifi:ID. The central HTTPS certificate and forwarding credentials are separate.

Open [Live Prototype](http://127.0.0.1:8765/#/live-prototype) with the local `.prototype/physical-operator.key`. Verify physical mode, the Wi-Fi badge, expected identity, fresh sequence, sensor health, interlocks and ACK timing in Devices. With load power isolated, verify low outputs at boot, on service exit, after hotspot loss and after reconnection. Confirm manual cutoff, watchdog and explicit reset/start behavior before [calibration](CALIBRATION.md). Do not rely on a wireless stop as an emergency disconnect.

## Trust, renewal and troubleshooting

- Pairing creates a new CA and two P-256 certificates valid for 365 days. The signing key is discarded. The edge stores its private key, certificates, expected client fingerprint and listener settings under the ignored `.prototype/wifi-<zone>-<id>/`. Restrict this directory to the local user. Never share or commit it. The SSID, passphrase and board private key are sent once over the trusted setup cable and stored in ESP32 NVS. Standard development boards do not guarantee encrypted storage. Protect physical access. No production flash encryption or hardware attestation is claimed.
- Each side validates the certificate chain and the exact provisioned peer fingerprint. The ESP32 checks a fixed zone-specific TLS name without a DNS lookup. It uses pairing time as a clock floor after a cold boot. This cannot establish current wall time independently. The laptop enforces client expiry against its own clock. Renew before expiry. Treat a lost board, compromised key or hotspot change as a new pairing.
- Existing profiles are never overwritten. To change settings or recover from incomplete pairing, stop the service, isolate loads, and verify the target board and port. A full flash erase **destroys firmware and all board NVS settings**. Use only on this dedicated board with authorization, for example `.pioenv/bin/python -m platformio run -d firmware -e industrial_wifi -t erase --upload-port /dev/ttyUSB0`. Substitute the appropriate executable, target and port. Reflash and provision with a fresh ID. Retire the old profile securely. A normal firmware upload can retain NVS.
- No setup prompt usually indicates existing NVS, the wrong target, a busy port or a charge-only cable. A bind error usually means the hotspot is down, the IP changed or another service owns the port. A waiting device can indicate isolation, a blocked port or incorrect hotspot credentials. Rising auth failures suggest mismatched credentials or certificate dates. Never disable verification. A missed reply closes the stream. Check interference and power, then wait for a fresh sync and inspect actual output state before any new approval.
- Rebuild all targets with `python -m platformio run -d firmware` in the PlatformIO environment. Run `python -m pytest tests/prototype/test_wireless.py -q` in the test environment. With Playwright and the browser installed, run `python -m scripts.prototype_browser --wifi` after the production build.
