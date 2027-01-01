#include <Arduino.h>
#include <ArduinoJson.h>
#include <Wire.h>
#include <esp_task_wdt.h>
#ifdef INDUSTRIAL
#include <OneWire.h>
#include <DallasTemperature.h>
OneWire bus(4);
DallasTemperature probe(&bus);
constexpr char zone[] = "industrial";
constexpr int channels = 1;
volatile uint32_t pulses;
void IRAM_ATTR pulse() { ++pulses; }
#else
constexpr char zone[] = "energy";
constexpr int channels = 2;
#endif

#ifdef URJA_WIFI
#include "wireless.h"
#endif

void emit(bool reply, const char *format, ...) {
  va_list args;
  va_start(args, format);
#ifdef URJA_WIFI
  radio::Packet packet{radio::current, {}};
  int n = vsnprintf(packet.data, sizeof packet.data, format, args);
  if (packet.generation && packet.generation == radio::active.load() &&
      n > 0 && n < (int)sizeof packet.data)
    xQueueOverwrite(reply ? radio::replies : radio::frames, &packet);
#else
  char data[256];
  int n = vsnprintf(data, sizeof data, format, args);
  if (n > 0 && n < (int)sizeof data) Serial.print(data);
#endif
  va_end(args);
}

constexpr int outputs[] = {25, 26}, enables[] = {32, 33};
uint32_t boot, seq, consumed, reported, contact, started;
int mask, enabled, health;
const char *fault = "sensor";
bool synced;
float a, b, c, d;

void drive(int target) {
  if (!mask && target) started = millis();
  mask = target;
  for (int i = 0; i < channels; ++i)
    digitalWrite(outputs[i], (mask >> i) & 1);
}

void trip(const char *reason) {
  drive(0);
  if (strcmp(fault, reason)) consumed = seq;
  fault = reason;
}

bool readRegs(byte addr, byte reg, byte *data, int n) {
  Wire.beginTransmission(addr);
  Wire.write(reg);
  if (Wire.endTransmission(false) || Wire.requestFrom(int(addr), n) != n) return false;
  for (int i = 0; i < n; ++i) data[i] = Wire.read();
  return true;
}

#ifdef INDUSTRIAL
uint32_t lastSample, windowStart, conversion, previousPulses;
double sum, squares;
float peak;
int count;
bool accelOK, tempOK;
void configureAccel() {
  byte id;
  accelOK = readRegs(0x68, 0x75, &id, 1) && id == 0x68;
  for (auto reg : {0x6b, 0x1a, 0x1c}) {
    Wire.beginTransmission(0x68);
    Wire.write(reg);
    Wire.write(reg == 0x1a ? 3 : 0);
    accelOK &= Wire.endTransmission() == 0;
  }
}
void sample(uint32_t now) {
  if (now - lastSample >= 10) {
    lastSample = now;
    byte bytes[6];
    if (!readRegs(0x68, 0x3b, bytes, 6)) {
      accelOK = false;
      health &= ~1;
    } else {
      float mag2 = 0;
      for (int i = 0; i < 6; i += 2) {
        float g = int16_t(bytes[i] << 8 | bytes[i+1]) / 16384.f;
        mag2 += g*g;
      }
      float x = sqrtf(mag2) - 1;
      sum += x;
      squares += x*x;
      peak = max(peak, fabsf(x));
      ++count;
    }
  }
  if (now - conversion >= 800) {
    d = probe.getTempCByIndex(0);
    tempOK = d >= -20 && d < 85;
    if (!tempOK) { probe.begin(); probe.setWaitForConversion(false); }
    probe.requestTemperatures();
    conversion = now;
    if (!tempOK) health &= ~2;
    else if (d >= 55) trip("hot");
  }
  if (now - windowStart >= 1000) {
    uint32_t total = pulses;
    c = (total - previousPulses) * 60000.f / (now - windowStart);
    previousPulses = total;
    windowStart = now;
    double mean = sum / max(count, 1);
    a = sqrt(fmax(0., squares / max(count, 1) - mean*mean));
    b = peak;
    health = (accelOK && count >= 80 ? 1 : 0) | (tempOK ? 2 : 0);
    if (!accelOK) configureAccel();
    count = 0;
    sum = squares = peak = 0;
    if (mask && now - started >= 2200 && c < 60) trip("stall");
  }
}
#else
uint32_t lastSample;
void sample(uint32_t now) {
  if (now - lastSample < 50) return;
  lastSample = now;
  byte shunt[2], voltage[2];
  health = 0;
  if (!readRegs(0x40, 1, shunt, 2) || !readRegs(0x40, 2, voltage, 2)) return;
  a = ((voltage[0] << 8 | voltage[1]) >> 3) * .004f;
  b = int16_t(shunt[0] << 8 | shunt[1]) * .1f; // mA with R100
  c = a*b;
  if (a >= 4.4 && a <= 5.5 && b >= -5) health = 1;
  if (b >= 500) trip("current");
}
#endif

void guard(uint32_t now) {
  enabled = 0;
  for (int i = 0; i < channels; ++i)
    if (!digitalRead(enables[i])) enabled |= 1 << i;
  if (synced && now - contact >= 3000) {
    synced = false;
    trip("timeout");
  }
  if (mask & ~enabled) trip("manual");
#ifdef INDUSTRIAL
  if (health != 3) trip("sensor");
  else if (d >= 55) trip("hot");
  else if (a >= .8 || b >= 1.5) trip("vibration");
  digitalWrite(16, mask != 0);
  digitalWrite(17, !mask && !strcmp(fault,"ok"));
  digitalWrite(18, strcmp(fault,"ok") != 0);
#else
  if (!health) trip("sensor");
  else if (b >= 500) trip("current");
#endif
}

void command(const char *line) {
  StaticJsonDocument<384> msg;
  if (deserializeJson(msg, line) || msg.size() != 5 || !msg[4].is<const char*>()) return;
  uint32_t ticket = msg[3];
  const char *op = msg[4];
  char canonical[128];
  snprintf(canonical, sizeof canonical, "[1,\"%s\",%u,%u,\"%s\"]", zone, boot, ticket, op);
  const char *result = "ack";
  uint32_t now = millis();
  guard(now);
  if (strcmp(line, canonical)) result = "scope";
  else if (!seq || ticket != seq || consumed == seq || now - reported >= 900) result = "expired";
  else {
    consumed = seq;
    if (!strcmp(op,"sync")) {
      drive(0);
      synced = true;
    } else if (!synced) result = "offline";
    else if (!strcmp(op,"off")) drive(0);
    else if (!strcmp(op,"ping")) {}
    else if (!strcmp(op,"reset")) {
#ifdef INDUSTRIAL
      bool safe = health == 3 && d < 55 && a < .8 && b < 1.5;
#else
      bool safe = health == 1 && b < 500;
#endif
      if (safe && !mask) fault = "ok";
      else result = "unsafe";
    } else if (channels == 2 && !strcmp(op,"shed")) drive(mask & 1);
    else {
      int bit = !strcmp(op,"on1") ? 1 : channels == 2 && !strcmp(op,"on2") ? 2 : 0;
      if (!bit) result = "unsupported";
      else if (strcmp(fault,"ok") || !(enabled & bit)) result = "unsafe";
      else drive(mask | bit);
    }
    if (!strcmp(result,"ack")) contact = now;
  }
  emit(true, "[1,\"%s\",%u,%u,\"%s\",%d]\n", zone, boot, ticket, result, mask);
}

void setup() {
  for (int i = 0; i < channels; ++i) {
    pinMode(outputs[i], OUTPUT);
    digitalWrite(outputs[i], LOW);
    pinMode(enables[i], INPUT_PULLUP);
  }
  Serial.begin(115200);
  boot = esp_random();
  Wire.begin(21,22);
  Wire.setTimeOut(15);
#ifdef INDUSTRIAL
  for (int pin : {27, 14, 13, 16, 17, 18}) pinMode(pin, OUTPUT);
  digitalWrite(27,HIGH);
  digitalWrite(14,LOW);
  digitalWrite(13,HIGH);
  pinMode(34, INPUT);
  attachInterrupt(34, pulse, FALLING);
  configureAccel();
  probe.begin();
  probe.setWaitForConversion(false);
  probe.requestTemperatures();
  conversion = millis();
#endif
#ifdef URJA_WIFI
  radio::begin();
#endif
  esp_task_wdt_init(5, true);
  esp_task_wdt_add(NULL);
}

void loop() {
  esp_task_wdt_reset();
  sample(millis());
  guard(millis());
#ifdef URJA_WIFI
  uint32_t link = radio::active.load();
  if (link != radio::current) {
    synced = false;
    trip("timeout");
    consumed = seq;
    radio::current = link;
  }
  radio::Packet request;
  if (link && xQueueReceive(radio::requests, &request, 0) == pdTRUE &&
      request.generation == link && link == radio::active.load())
    command(request.data);
#else
  static char line[128];
  static size_t len;
  for (int n = 0; n < 128 && Serial.available(); ++n) {
    char ch = Serial.read();
    if (ch == '\n') {
      if (len < sizeof line) { line[len] = 0; command(line); }
      len = 0;
    } else if (!ch) len = sizeof line;
    else if (len < sizeof line) line[len++] = ch;
  }
#endif
  uint32_t now = millis();
  if (now - reported >= 1000) {
    reported = now;
    ++seq;
    emit(false, "[1,\"%s\",%u,%u,%u,%d,%d,%d,\"%s\",[%.5f,%.5f,%.3f,%.3f]]\n",
                  zone, boot, seq, now, mask, enabled, health, fault, a,b,c,d);
  }
  delay(1);
}
