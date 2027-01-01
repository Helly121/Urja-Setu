# Bench wiring and commissioning

**Unverified hardware design.** Use only guarded, current-limited 5 V DC bench loads under supervision. Never connect mains, production machinery or a safety function. Disconnect USB and load power before changing wiring. The board assumed here is the classic ESP32-WROOM-32 DevKit V1, not a C3/S3 or PSRAM board. Pin numbers are GPIO numbers. Confirm the exact breakout schematics and motor stall current before connecting anything.

## Power and cutoff

Power each ESP32 via USB. For [Wi-Fi](WIFI_SETUP.md), the USB input can be powered independently of the laptop after flashing and pairing. Use a separate regulated, fused, current-limited 5 V supply sized for starting current, driver losses, both loads and relay coils. Never bridge positive supply rails or run load current through USB, GPIO or a solderless breadboard. Tie ESP ground, sensor ground, driver ground and supply negative at a low-impedance common point per bench. Route motor return separately from sensor return. If using genuinely isolated relays follow their isolation design and verify input-side reference. Use only 3.3 V signals and pull-ups at the ESP. Measure module outputs before connection. Level-shift or replace incompatible breakouts.

Use a maintained, DC-rated, two-pole cutoff for each enable. One pole physically opens VM or the corresponding load supply in OFF. The second dry pole connects the indicated GPIO to GND only in RUN. Add an external 10 kΩ pull-up to 3.3 V on each sense input. Fail open. Use an upstream manual-reset no-voltage release to prevent restarting after a load-rail interruption that leaves the ESP powered. A GPIO cannot detect every supply interruption, welded contact or shorted driver. Use a hardware disconnect within reach. Never rely on browser stop or communications loss for emergency isolation.

## 01 · Industrial

| Part | Wiring |
|---|---|
| MPU6050 | 3.3 V-compatible board, SDA 21, SCL 22, AD0 low for 0x68. Verify regulator headroom and 3.3 V pull-ups. Rigid mount away from blades. |
| DS18B20 | Powered three-wire mode, VDD 3.3 V, GND, DQ 4 with 4.7 kΩ to 3.3 V. Verify lead order. |
| TCRT5000 | Conditioned 3.3 V digital output to 34, external 10 kΩ pull-up to 3.3 V for open collector. One reflective mark, one falling edge per revolution. No 5 V digital or analog output. |
| TB6612FNG | VCC 3.3 V, VM switched 5 V, STBY 25 with 10 kΩ pull-down, AIN1 27, AIN2 14, PWMA 13. AO1/AO2 to motor. Tie unused B inputs low. Disable any breakout STBY strap. |
| Fan and cutoff | Use a small guarded motor compatible with full-duty forward operation. Switch VM upstream, auxiliary RUN contact on 32. Check stall and thermal ratings against the actual driver board. |
| Status | 16 green output requested, 17 amber ready/off, 18 red latched. Each GPIO through 470 Ω to its LED anode, cathode to GND. |

Place 100 nF ceramic and 10 µF local bypass at each driver supply as in the [Toshiba application diagram](https://toshiba.semicon-storage.com/info/TB6612FNG_datasheet_en_20141001.pdf?did=10660&prodName=TB6612FNG#page=7). Check motor suppression and bulk capacitance for your harness. GPIO34 is input-only and needs external bias. [Espressif GPIO reference](https://docs.espressif.com/projects/esp-idf/en/latest/esp32/api-reference/peripherals/gpio.html). The asynchronous conversion assumes one externally powered [DS18B20](https://www.analog.com/media/en/technical-documentation/data-sheets/DS18B20.pdf).

## 02 · Energy

| Part | Wiring |
|---|---|
| INA219 | 3.3 V logic, SDA 21, SCL 22, address 0x40, **R100 shunt (0.1 Ω)** and default continuous mode. Fused 5 V to VIN+, VIN− feeds both switched branches. [TI reference](https://www.ti.com/product/INA219). |
| Relay board | IN1 25, IN2 26, external 10 kΩ pull-downs. Supply coils from separate 5 V upstream of shunt. Requires active-HIGH, 3.3 V-compatible buffered inputs, flyback suppression and verified LOW/open/reset = off. |
| Loads | Each branch runs from VIN− through its own physical enable pole to COM, NO to a current-limited 5 V LED module, return to supply negative. Leave NC unused. Channel 2 is low priority. |
| Enable sense | Channel 1 on 32 and channel 2 on 33, separate dry contacts to ground. |

Verify IN thresholds, current, input pull-ups, JD-VCC jumper and optocoupler wiring for the specific relay. Reject boards that backfeed 5 V, chatter on reset or energize on floating input. Active-LOW boards need an appropriate fail-off inversion stage and renewed commissioning. Do not just reverse a software constant.

## Physical acceptance checklist

- [ ] Verify protective hardware, fan guard, polarity, grounding, insulation, actual shunt and sensor voltages with power isolated as appropriate.
- [ ] With load circuits disconnected, upload each image, check cold boot, reset, serial open/close, watchdog and application exit with a meter on outputs. No output may assert on boot or reconnect.
- [ ] With loads isolated, check Wi-Fi pairing, loss of hotspot, edge restart and reconnection. Verify outputs stay low until an explicit reset and separate manual start. Record real board ACK timing.
- [ ] Confirm board identity, masks and sensor health. Check each mechanical cutoff interrupts the power path independently with a continuity meter while unpowered.
- [ ] Using unloaded outputs first, verify reset alone leaves all off, then explicit enable, manual drop, loss of heartbeat and no automatic re-enable. Check power-return lockout.
- [ ] Only after those checks, connect normal rated loads under supervision, one branch at a time. Verify direction, noise, temperatures, measured current, normal stop and calibration. Record observed timings and sign off locally.
- [ ] Keep heat, stall, overcurrent, obstruction, sensor faults and malformed commands in the virtual lab. Do not create dangerous faults on the bench.
