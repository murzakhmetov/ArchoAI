// ArchoAI "Box": ESP32 + DHT sensor + fans, synced with Firebase Realtime Database.
//
// Database layout (the app reads and writes the same names, see
// archoai_app/lib/models/box_data.dart):
//   /box/telemetry  this board writes (PUT every TELEMETRY_INTERVAL_MS)
//     {"temperature":23.4,"humidity":55.0,"fan_on":true,"fan_power":60,
//      "mode":"auto","updated_at":{".sv":"timestamp"}}
//   /box/control    the app writes, this board reads (GET every CONTROL_INTERVAL_MS)
//     {"mode":"auto"|"manual","enabled":true,"power":0-100}
//
// Default is auto: the board sets the fan power from its own sensor. When the
// app sets mode "manual", the board applies "enabled" and "power" instead.
// No control node, a bad answer or a long network loss also mean auto.
//
// Libraries: "DHT sensor library" (Adafruit), "ArduinoJson" 7.x (Benoit Blanchon).
// Board: ESP32 Arduino core 2.x or 3.x.

#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <DHT.h>

// === Config ===
#define WIFI_SSID      "YOUR_WIFI"
#define WIFI_PASSWORD  "YOUR_PASSWORD"
// No trailing slash. Add "?auth=<token>" handling below if the rules need auth.
#define FIREBASE_URL   "https://wro-final-default-rtdb.asia-southeast1.firebasedatabase.app"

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

#define TELEMETRY_INTERVAL_MS   5000
#define CONTROL_INTERVAL_MS     2000
#define CONTROL_STALE_MS        60000   // no answer this long: back to auto
#define SENSOR_STALE_MS         30000   // no good DHT read this long: sensor counts as lost
#define WIFI_RETRY_MS           10000

DHT dht(DHT_PIN, DHT_TYPE);
WiFiClientSecure tls;

struct Control {
  bool manual = false;
  bool enabled = true;
  int power = 100;
};

Control control;
unsigned long lastControlOk = 0;
unsigned long lastTelemetry = 0;
unsigned long lastControlPoll = 0;
unsigned long lastWifiRetry = 0;
unsigned long lastSensorOk = 0;

float temperature = NAN;
float humidity = NAN;
bool fanOn = false;
int fanPower = 0;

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

int autoPower() {
  if (isnan(temperature) || isnan(humidity)) return 100;  // sensor lost: ventilate to be safe
  if (temperature >= AUTO_TEMP_HIGH || humidity >= AUTO_HUM_HIGH) return 100;
  if (temperature >= AUTO_TEMP_MID || humidity >= AUTO_HUM_MID) return 60;
  return 0;
}

bool manualActive() {
  return control.manual && millis() - lastControlOk < CONTROL_STALE_MS;
}

void applyFans() {
  if (manualActive()) {
    fanWrite(control.enabled ? control.power : 0);
  } else {
    fanWrite(autoPower());
  }
}

// GET /box/control.json. Answer "null" (no node yet) means auto.
void pollControl() {
  HTTPClient http;
  http.begin(tls, String(FIREBASE_URL) + "/box/control.json");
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

// PUT /box/telemetry.json: replaces the node, so stale fields never linger.
void sendTelemetry() {
  JsonDocument doc;
  if (!isnan(temperature)) doc["temperature"] = roundf(temperature * 10) / 10.0;
  if (!isnan(humidity))    doc["humidity"]    = roundf(humidity * 10) / 10.0;
  doc["fan_on"]    = fanOn;
  doc["fan_power"] = fanPower;
  doc["mode"]      = manualActive() ? "manual" : "auto";
  doc["updated_at"][".sv"] = "timestamp";   // Firebase fills in the server time
  String body;
  serializeJson(doc, body);

  HTTPClient http;
  http.begin(tls, String(FIREBASE_URL) + "/box/telemetry.json");
  http.addHeader("Content-Type", "application/json");
  int code = http.PUT(body);
  Serial.printf("[telemetry] %d %s\n", code, body.c_str());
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
  // network could feed fake commands. Use tls.setCACert(...) for production.
  tls.setInsecure();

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
    // Sensor lost: drop the old values, so auto mode ventilates and the app
    // gets no frozen readings with a fresh timestamp.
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

  if (online && now - lastTelemetry >= TELEMETRY_INTERVAL_MS) {
    lastTelemetry = now;
    sendTelemetry();
  }

  delay(200);
}
