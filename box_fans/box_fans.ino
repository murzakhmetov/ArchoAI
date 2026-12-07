// ArchoAI "Box": ESP32 + DHT sensor + fans.
//
// Readings go to Supabase, the fans go through Firebase Realtime Database:
//
//   Supabase  POST <SUPABASE_URL>/rest/v1/box_data        every READINGS_INTERVAL_MS
//             {"temperature":23.4,"humidity":55.0}
//             Only these two columns: the server sets id and created_at, and refuses
//             values outside the sensor ranges or more than one row per 2 seconds
//             (migration supabase/migrations/20261203000003_box_data.sql).
//
//   Firebase  PUT <FIREBASE_URL>/box/state.json             every STATE_INTERVAL_MS
//             {"fan_on":true,"fan_power":60,"mode":"auto","updated_at":{".sv":"timestamp"}}
//             GET <FIREBASE_URL>/box/control.json           every CONTROL_INTERVAL_MS
//             {"mode":"auto"|"manual","enabled":true,"power":0-100}   (written by the app)
//
// Default is auto: the board sets the fan power from its own sensor. When the app sets
// mode "manual", the board applies "enabled" and "power" instead. No control node, a bad
// answer or 60 s without an answer from Firebase also mean auto.
//
// Libraries: "DHT sensor library" (Adafruit), "ArduinoJson" 7.x (Benoit Blanchon).
// Board: ESP32 Arduino core 2.x or 3.x.

#include <WiFi.h>
#include <WiFiClient.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <DHT.h>

// === Config ===
// The Wi-Fi name and password (and FIREBASE_AUTH, if the database needs one) are in secrets.h next
// to this file: copy secrets.example.h to secrets.h and put them there. secrets.h is git-ignored, so
// they never end up in the repository.
#if __has_include("secrets.h")
#include "secrets.h"
#if !defined(WIFI_SSID) || !defined(WIFI_PASSWORD)
#error "secrets.h must define WIFI_SSID and WIFI_PASSWORD (see secrets.example.h)"
#endif
#else
#error "secrets.h is missing: copy box_fans/secrets.example.h to box_fans/secrets.h and fill in WIFI_SSID and WIFI_PASSWORD"
#define WIFI_SSID      ""  // only so that the error above is the only one
#define WIFI_PASSWORD  ""
#endif

// Supabase server for the readings. Pick ONE (the app shows Box readings from the server
// it is connected to; server/replicate.py does not copy box_data between servers):
//   Raspberry Pi (ESP32 on the Pi's Wi-Fi): "http://10.226.234.214:54321" and the Pi's
//     publishable key (SUPABASE_KEY in archoai_app/.env, the same key as monitoring.cpp).
//   Cloud project: "https://wvhdhfddtusppjmsgmvn.supabase.co" and that project's
//     publishable key (sb_publishable_...). Never a secret key.
#define SUPABASE_URL   "http://YOUR-SUPABASE-SERVER:54321"
#define SUPABASE_KEY   "sb_publishable_YOUR_KEY"

// Firebase Realtime Database of the fans. No trailing slash.
#define FIREBASE_URL   "https://wro-final-default-rtdb.asia-southeast1.firebasedatabase.app"
// FIREBASE_AUTH (in secrets.h): only when the database rules require auth, an ID token or database
// secret. Not defined or empty = none.
#ifndef FIREBASE_AUTH
#define FIREBASE_AUTH  ""
#endif

#define DHT_PIN    26
#define DHT_TYPE   DHT11          // DHT22 if you use that sensor
// One PWM pin drives all fans (through a MOSFET or the PWM wire of 4-pin fans).
#define FAN_PIN    25
#define FAN_PWM_FREQ  25000       // 25 kHz: inaudible, the standard for 4-pin PC fans
#define FAN_PWM_BITS  8           // duty 0-255
#define FAN_MIN_DUTY_PERCENT 30   // below this many fans stall; 1-29 % is raised to it

// Auto mode thresholds
#define AUTO_TEMP_HIGH   28.0     // °C:  >= this, fans at 100 %
#define AUTO_TEMP_MID    25.0     // °C:  >= this, fans at 60 %
#define AUTO_HUM_HIGH    70.0     // %:   >= this, fans at 100 %
#define AUTO_HUM_MID     60.0     // %:   >= this, fans at 60 %
// The fans switch DOWN later than they switch up, so a reading that jitters around a threshold
// (the DHT11 steps in whole degrees and whole percent) does not turn them on and off every 2 s:
//   100 % -> 60 % only below AUTO_TEMP_HIGH - AUTO_TEMP_BAND (27 C) AND AUTO_HUM_HIGH - AUTO_HUM_BAND (68 %)
//    60 % -> off  only below AUTO_TEMP_MID  - AUTO_TEMP_BAND (24 C) AND AUTO_HUM_MID  - AUTO_HUM_BAND (58 %)
#define AUTO_TEMP_BAND   1.0      // °C
#define AUTO_HUM_BAND    2.0      // %

#define READINGS_INTERVAL_MS    5000    // Supabase allows one row per 2 s
#define STATE_INTERVAL_MS       5000
#define CONTROL_INTERVAL_MS     2000
#define CONTROL_STALE_MS        60000   // no answer this long: back to auto
#define SENSOR_STALE_MS         30000   // no good DHT read this long: sensor counts as lost
#define READING_POST_MAX_AGE_MS 10000   // a reading older than this is not posted as a fresh row
#define WIFI_RETRY_MS           10000

DHT dht(DHT_PIN, DHT_TYPE);
// One client per server: HTTPClient keeps a connection open for reuse, and a
// shared client would send the next request to the previous host.
WiFiClient plain;               // http:// Supabase (the Pi on the local network)
WiFiClientSecure tlsFirebase;   // https:// Firebase
WiFiClientSecure tlsSupabase;   // https:// Supabase cloud

struct Control {
  bool manual = false;
  bool enabled = true;
  int power = 100;
};

Control control;
unsigned long lastControlOk = 0;
unsigned long lastReadings = 0;
unsigned long lastState = 0;
unsigned long lastControlPoll = 0;
unsigned long lastWifiRetry = 0;
unsigned long lastSensorOk = 0;

float temperature = NAN;
float humidity = NAN;
bool fanOn = false;
int fanPower = 0;
int autoLevel = 0;              // last level chosen in auto mode (0, 60 or 100), for the hysteresis

bool beginSupabase(HTTPClient &http, const String &url) {
  if (url.startsWith("https://")) return http.begin(tlsSupabase, url);
  return http.begin(plain, url);
}

String firebaseUrl(const char *path) {
  String url = String(FIREBASE_URL) + path;
  if (strlen(FIREBASE_AUTH) > 0) url += String("?auth=") + FIREBASE_AUTH;
  return url;
}

void fanWrite(int percent) {
  percent = constrain(percent, 0, 100);
  if (percent > 0 && percent < FAN_MIN_DUTY_PERCENT) percent = FAN_MIN_DUTY_PERCENT;
  int duty = map(percent, 0, 100, 0, (1 << FAN_PWM_BITS) - 1);
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  ledcWrite(FAN_PIN, duty);
#else
  ledcWrite(0, duty);
#endif
  fanPower = percent;
  fanOn = percent > 0;
}

// Auto fan level (0, 60 or 100 %) for a reading, given the level the fans have now (hysteresis, see
// AUTO_TEMP_BAND). The switch-on points are the plain thresholds; the switch-off points are lower.
int autoPowerFor(float t, float h, int current) {
  if (isnan(t) || isnan(h)) return 100;  // sensor lost: ventilate to be safe
  if (t >= AUTO_TEMP_HIGH || h >= AUTO_HUM_HIGH) return 100;
  if (current >= 100 && (t >= AUTO_TEMP_HIGH - AUTO_TEMP_BAND || h >= AUTO_HUM_HIGH - AUTO_HUM_BAND)) return 100;
  if (t >= AUTO_TEMP_MID || h >= AUTO_HUM_MID) return 60;
  if (current >= 60 && (t >= AUTO_TEMP_MID - AUTO_TEMP_BAND || h >= AUTO_HUM_MID - AUTO_HUM_BAND)) return 60;
  return 0;
}

int autoPower() {
  bool lost = isnan(temperature) || isnan(humidity);
  int level = autoPowerFor(temperature, humidity, autoLevel);
  autoLevel = lost ? 0 : level;  // a lost sensor leaves no level to hold on to
  return level;
}

// True while the last good DHT read is recent enough to post it as a new row. The fans keep the old
// value for SENSOR_STALE_MS; the database must not get a frozen value with a fresh time.
bool readingFresh(unsigned long now, unsigned long lastGoodRead) {
  return now - lastGoodRead < READING_POST_MAX_AGE_MS;
}

bool manualActive() {
  return control.manual && millis() - lastControlOk < CONTROL_STALE_MS;
}

void applyFans() {
  if (manualActive()) {
    autoLevel = 0;  // back in auto mode the hysteresis starts from "off"
    fanWrite(control.enabled ? control.power : 0);
  } else {
    fanWrite(autoPower());
  }
}

// GET /box/control.json. Answer "null" (no node yet) means auto.
void pollControl() {
  HTTPClient http;
  http.begin(tlsFirebase, firebaseUrl("/box/control.json"));
  int code = http.GET();
  if (code == 200) {
    String body = http.getString();
    JsonDocument doc;
    if (body == "null") {
      control = Control();
      lastControlOk = millis();
    } else if (!deserializeJson(doc, body)) {
      String mode = doc["mode"] | "auto";
      mode.toLowerCase();
      control.manual  = mode == "manual";
      control.enabled = doc["enabled"].is<const char*>()
          ? String(doc["enabled"].as<const char*>()) != "off" && String(doc["enabled"].as<const char*>()) != "false"
          : (doc["enabled"] | true);
      control.power   = constrain(doc["power"].is<const char*>()
          ? String(doc["power"].as<const char*>()).toInt()
          : (int)(doc["power"] | 100), 0, 100);
      lastControlOk = millis();
    } else {
      Serial.println("[control] bad JSON: " + body);
    }
  } else {
    Serial.printf("[control] HTTP %d\n", code);
  }
  http.end();
}

// PUT /box/state.json: the real fan state, shown by the app.
void sendFanState() {
  JsonDocument doc;
  doc["fan_on"]    = fanOn;
  doc["fan_power"] = fanPower;
  doc["mode"]      = manualActive() ? "manual" : "auto";
  doc["updated_at"][".sv"] = "timestamp";   // Firebase fills in the server time
  String body;
  serializeJson(doc, body);

  HTTPClient http;
  http.begin(tlsFirebase, firebaseUrl("/box/state.json"));
  http.addHeader("Content-Type", "application/json");
  int code = http.PUT(body);
  Serial.printf("[fans] %d %s\n", code, body.c_str());
  http.end();
}

// POST /rest/v1/box_data: one reading. Skipped while the sensor is lost or silent (no fake numbers).
// now: the time of this loop's DHT read. A fresh millis() would include the slow Firebase requests
// before this call (up to ~5 s each), and a good reading would count as old.
void sendReadings(unsigned long now) {
  if (isnan(temperature) || isnan(humidity)) return;
  if (!readingFresh(now, lastSensorOk)) return;  // DHT silent for a while: do not repeat the old numbers
  JsonDocument doc;
  doc["temperature"] = roundf(temperature * 10) / 10.0;
  doc["humidity"]    = roundf(humidity * 10) / 10.0;
  String body;
  serializeJson(doc, body);

  HTTPClient http;
  beginSupabase(http, String(SUPABASE_URL) + "/rest/v1/box_data");
  http.addHeader("Content-Type", "application/json");
  http.addHeader("apikey", SUPABASE_KEY);
  http.addHeader("Authorization", String("Bearer ") + SUPABASE_KEY);
  http.addHeader("Prefer", "return=minimal");
  int code = http.POST(body);
  if (code >= 200 && code < 300) {
    Serial.printf("[supabase] %d %s\n", code, body.c_str());
  } else if (code < 0) {
    Serial.printf("[supabase] request failed: %s\n", http.errorToString(code).c_str());
  } else {
    // 401: wrong key; 42501 in the body: value out of range; 54001: more than one row per 2 s
    Serial.printf("[supabase] HTTP %d: %s\n", code, http.getString().c_str());
  }
  http.end();
}

void setup() {
  Serial.begin(115200);
  dht.begin();

#if ESP_ARDUINO_VERSION_MAJOR >= 3
  ledcAttach(FAN_PIN, FAN_PWM_FREQ, FAN_PWM_BITS);
#else
  ledcSetup(0, FAN_PWM_FREQ, FAN_PWM_BITS);
  ledcAttachPin(FAN_PIN, 0);
#endif
  fanWrite(0);

  // Skips certificate checks: simple, but anyone able to spoof DNS on this
  // network could feed fake commands. Use setCACert(...) on both clients for production.
  tlsFirebase.setInsecure();
  tlsSupabase.setInsecure();

  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  unsigned long start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 15000) delay(300);
  Serial.println(WiFi.status() == WL_CONNECTED ? "WiFi OK" : "WiFi timeout, running auto offline");
}

void loop() {
  unsigned long now = millis();

  float t = dht.readTemperature();
  float h = dht.readHumidity();
  if (!isnan(t) && !isnan(h)) {
    temperature = t;
    humidity = h;
    lastSensorOk = now;
  } else if (now - lastSensorOk >= SENSOR_STALE_MS) {
    // Sensor lost: drop the old values, so auto mode ventilates and no frozen
    // readings are sent.
    temperature = NAN;
    humidity = NAN;
  }

  bool online = WiFi.status() == WL_CONNECTED;
  if (!online && now - lastWifiRetry >= WIFI_RETRY_MS) {
    lastWifiRetry = now;
    WiFi.reconnect();
  }

  if (online && now - lastControlPoll >= CONTROL_INTERVAL_MS) {
    lastControlPoll = now;
    pollControl();
  }

  applyFans();   // runs offline too: auto mode keeps working without WiFi

  if (online && now - lastState >= STATE_INTERVAL_MS) {
    lastState = now;
    sendFanState();
  }

  if (online && now - lastReadings >= READINGS_INTERVAL_MS) {
    lastReadings = now;
    sendReadings(now);
  }

  delay(200);
}
