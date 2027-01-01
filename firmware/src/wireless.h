#pragma once
#include <WiFiClientSecure.h>
#include <Preferences.h>
#include <atomic>
#include <sys/time.h>

// Only the Arduino loop touches GPIO and command state. Network operations
// may block, so pass bounded packets tagged with their TLS session generation.
namespace radio {
struct Packet {
  uint32_t generation;
  char data[256];
};
QueueHandle_t frames, requests, replies;
std::atomic<uint32_t> active{0};
uint32_t current;
DynamicJsonDocument config(6144);
String stored;

bool configure() {
  Preferences prefs;
  if (!prefs.begin("urja-wifi", false)) return false;
  stored = prefs.getString("config", "");
  bool fresh = !stored.length();
  if (fresh) {
    // One-time setup only. No telemetry or actuator commands on this port.
    for (;;) {
      Serial.printf("PROVISION %s\n", zone);
      for (int i = 0; i < 100 && !Serial.available(); ++i) delay(10);
      if (Serial.available()) break;
    }
    Serial.setTimeout(1500);
    static char buf[4096];
    size_t n = Serial.readBytesUntil('\n', buf, 4095);
    buf[n] = 0;
    stored = buf;
    memset(buf, 0, sizeof buf);
    if (n == 4095) return false;
  }
  if (deserializeJson(config, stored) || strcmp(config["zone"] | "", zone)) return false;
  for (auto name : {"ssid","password","id","ip","host","ca","cert","key","pin"})
    if (!strlen(config[name] | "")) return false;
  if (strlen(config["pin"] | "") != 64 || !config["port"].as<uint16_t>()) return false;
  IPAddress address;
  if (!address.fromString(config["ip"].as<const char*>())) return false;
  if (fresh) {
    if (prefs.putString("config", stored) != stored.length()) return false;
    Serial.printf("SAVED %s\n", zone);
  }
  prefs.end();
  stored = "";
  // Offline clock floor. Also require the exact provisioned server leaf.
  timeval tv{config["epoch"].as<time_t>(), 0};
  if (time(nullptr) < tv.tv_sec) settimeofday(&tv, nullptr);
  return true;
}

bool pinned(WiFiClientSecure &client) {
  uint8_t digest[32];
  if (!client.getFingerprintSHA256(digest)) return false;
  char hex[65];
  for (int i = 0; i < 32; ++i) snprintf(hex + 2*i, 3, "%02x", digest[i]);
  return !strcmp(hex, config["pin"].as<const char*>());
}

bool sendPacket(WiFiClientSecure &client, Packet &p, uint32_t generation) {
  size_t n = strlen(p.data);
  return p.generation == generation && n && n < sizeof p.data &&
         client.write((const uint8_t*)p.data, n) == n;
}

bool cycle(WiFiClientSecure &client, uint32_t generation) {
  Packet p{};
  uint32_t start = millis();
  while (xQueueReceive(frames, &p, pdMS_TO_TICKS(20)) != pdTRUE) {
    if (!client.connected() || WiFi.status() != WL_CONNECTED || millis()-start >= 1500)
      return false;
  }
  if (!sendPacket(client, p, generation)) return false;
  start = millis();
  size_t n = 0;
  while (millis()-start < 900 && client.connected()) {
    int ch = client.available() ? client.read() : -1;
    if (ch < 0) { delay(2); continue; }
    if (!ch || n >= 127) return false;
    if (ch != '\n') { p.data[n++] = char(ch); continue; }
    p.data[n] = 0;
    return xQueueSend(requests, &p, 0) == pdTRUE &&
           xQueueReceive(replies, &p, pdMS_TO_TICKS(300)) == pdTRUE &&
           sendPacket(client, p, generation);
  }
  return false;
}

void worker(void *) {
  if (!configure()) {
    Serial.println("Provisioning failed. Check zone and reset.");
    vTaskDelete(nullptr);
    return;
  }
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.setAutoReconnect(true);
  WiFi.begin(config["ssid"].as<const char*>(), config["password"].as<const char*>());
  IPAddress ip;
  ip.fromString(config["ip"].as<const char*>());
  uint32_t generation = 0;
  for (;;) {
    for (int i=0; i<40 && WiFi.status()!=WL_CONNECTED; ++i) delay(250);
    if (WiFi.status()!=WL_CONNECTED) { WiFi.reconnect(); continue; }
    WiFiClientSecure client;
    client.setTimeout(2);
    client.setHandshakeTimeout(4);
    if (client.connect(ip, config["port"].as<uint16_t>(), config["host"].as<const char*>(),
                       config["ca"].as<const char*>(), config["cert"].as<const char*>(),
                       config["key"].as<const char*>()) && pinned(client)) {
      xQueueReset(frames);
      xQueueReset(requests);
      xQueueReset(replies);
      active = ++generation;
      while (cycle(client, generation)) {}
      active = 0;
    }
    client.stop();
    delay(1500);
  }
}

void begin() {
  frames = xQueueCreate(1, sizeof(Packet));
  requests = xQueueCreate(1, sizeof(Packet));
  replies = xQueueCreate(1, sizeof(Packet));
  if (frames && requests && replies)
    xTaskCreatePinnedToCore(worker, "edge-tls", 16384, nullptr, 1, nullptr, 0);
}
}  // namespace radio
