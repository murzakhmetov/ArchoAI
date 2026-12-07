"""Stand-in Arduino/ESP32 headers, so the board firmware can be compiled and run on a normal computer.

There is no Arduino toolchain on the build machines. This module holds minimal stand-ins for every
library header that monitoring.cpp, box_fans/box_fans.ino and turntable/turntable.ino include. Each
stand-in declares the real library signatures the firmware calls (a wrong call fails to compile) and a
tiny fake behind them: a clock that delay() advances, a scripted DHT / DS18B20, an HTTP client that
records what is posted, an OLED that records what is printed. The other test_firmware_*.py files
compile the real firmware files against them with g++ and drive the real loop().

    python3 server/tests/test_firmware_stubs.py <directory>     # writes the headers there

The tests here only prove that the stand-ins themselves compile and that the firmware files still
compile against them. They skip when g++ is missing.
"""
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
GXX = shutil.which("g++")

ARDUINO_H = r'''
#pragma once
#include <math.h>
#include <stdint.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <string>
#include <vector>
#include <map>
#include <memory>
#include <functional>
#include <utility>
#include <algorithm>
using std::min;
using std::max;

#ifndef ESP_ARDUINO_VERSION_MAJOR
#define ESP_ARDUINO_VERSION_MAJOR 3
#endif

#define PI 3.1415926535897932384626433832795
#define HIGH 1
#define LOW 0
#define INPUT 0
#define OUTPUT 1
#define constrain(amt, low, high) ((amt) < (low) ? (low) : ((amt) > (high) ? (high) : (amt)))
typedef uint8_t byte;

class String {
 public:
  String(const char *s = "") : s_(s ? s : "") {}
  String(const String &o) : s_(o.s_) {}
  String(char c) : s_(1, c) {}
  String(int v, unsigned char base = 10) : s_(std::to_string(v)) { (void)base; }
  String(unsigned int v, unsigned char base = 10) : s_(std::to_string(v)) { (void)base; }
  String(long v, unsigned char base = 10) : s_(std::to_string(v)) { (void)base; }
  String(unsigned long v, unsigned char base = 10) : s_(std::to_string(v)) { (void)base; }
  String(float v, unsigned char decimalPlaces = 2) { fmt(v, decimalPlaces); }
  String(double v, unsigned char decimalPlaces = 2) { fmt(v, decimalPlaces); }
  String &operator=(const String &o) { s_ = o.s_; return *this; }
  String &operator=(const char *c) { s_ = c ? c : ""; return *this; }
  String &operator+=(const String &o) { s_ += o.s_; return *this; }
  String &operator+=(const char *c) { s_ += c; return *this; }
  friend String operator+(const String &a, const String &b) { return String((a.s_ + b.s_).c_str()); }
  friend String operator+(const String &a, const char *b) { return String((a.s_ + b).c_str()); }
  friend String operator+(const char *a, const String &b) { return String((std::string(a) + b.s_).c_str()); }
  bool operator==(const String &o) const { return s_ == o.s_; }
  bool operator==(const char *c) const { return s_ == c; }
  bool operator!=(const String &o) const { return s_ != o.s_; }
  bool operator!=(const char *c) const { return s_ != c; }
  const char *c_str() const { return s_.c_str(); }
  unsigned int length() const { return (unsigned int)s_.size(); }
  bool startsWith(const String &p) const { return s_.compare(0, p.s_.size(), p.s_) == 0; }
  void toLowerCase() { for (auto &c : s_) c = (char)tolower((unsigned char)c); }
  void toUpperCase() { for (auto &c : s_) c = (char)toupper((unsigned char)c); }
  void trim() {
    size_t b = s_.find_first_not_of(" \t\r\n");
    size_t e = s_.find_last_not_of(" \t\r\n");
    s_ = b == std::string::npos ? "" : s_.substr(b, e - b + 1);
  }
  long toInt() const { return atol(s_.c_str()); }
  float toFloat() const { return (float)atof(s_.c_str()); }
  double toDouble() const { return atof(s_.c_str()); }
  int indexOf(char c) const { size_t p = s_.find(c); return p == std::string::npos ? -1 : (int)p; }
  String substring(unsigned int from) const { return String(s_.substr(from).c_str()); }
  String substring(unsigned int from, unsigned int to) const { return String(s_.substr(from, to - from).c_str()); }
  char operator[](unsigned int i) const { return s_[i]; }
  std::string s_;

 private:
  void fmt(double v, unsigned char d) {
    char buf[64];
    snprintf(buf, sizeof buf, "%.*f", (int)d, v);
    s_ = buf;
  }
};

class Print {
 public:
  virtual ~Print() {}
  size_t print(const char *c) { out(c); return strlen(c); }
  size_t print(const String &s) { out(s.c_str()); return s.length(); }
  size_t print(int v) { return print(String(v)); }
  size_t print(long v) { return print(String(v)); }
  size_t print(float v, int d = 2) { return print(String(v, (unsigned char)d)); }
  size_t println(const char *c) { out(c); out("\n"); return strlen(c) + 1; }
  size_t println(const String &s) { out(s.c_str()); out("\n"); return s.length() + 1; }
  size_t println(int v) { return println(String(v)); }
  size_t println(long v) { return println(String(v)); }
  size_t println(void) { out("\n"); return 1; }
  size_t printf(const char *fmt, ...) __attribute__((format(printf, 2, 3))) {
    char buf[1024];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(buf, sizeof buf, fmt, ap);
    va_end(ap);
    out(buf);
    return n < 0 ? 0 : (size_t)n;
  }
 protected:
  virtual void out(const char *) {}
};

class HardwareSerial : public Print {
 public:
  void begin(unsigned long baud) { (void)baud; }
  int available() { return 0; }
  String readStringUntil(char terminator) { (void)terminator; return String(); }
 protected:
  void out(const char *c) override { fputs(c, stderr); }
};
extern HardwareSerial Serial;

// ---- fake world shared by all the stand-ins -------------------------------------------------------
namespace fake {
struct Post { std::string method, url, body; unsigned long at; };
struct World {
  unsigned long now_ms = 0;                     // millis(); delay() advances it
  bool wifi_connected = true;
  std::function<float()> dht_temperature = [] { return 22.0f; };
  std::function<float()> dht_humidity = [] { return 50.0f; };
  std::function<float()> ds_temperature = [] { return 20.0f; };
  int ds_requests = 0, ds_reads = 0;
  int analog_raw = 2000;                        // analogRead() of every pin
  unsigned analog_mv = 1500;                    // analogReadMilliVolts()
  int http_get_code = -1;                       // answer of HTTPClient::GET()
  std::function<unsigned long(const std::string &)> http_delay_ms =  // how long a request to this URL takes
      [](const std::string &) { return 0UL; };
  std::vector<Post> posts;                      // every POST / PUT
  std::string oled;                             // everything printed on the OLED since clearDisplay()
};
inline World &w() { static World world; return world; }
}  // namespace fake

inline unsigned long millis() { return fake::w().now_ms; }
inline unsigned long micros() { return fake::w().now_ms * 1000UL; }
inline void delay(unsigned long ms) { fake::w().now_ms += ms; }
inline void delayMicroseconds(unsigned int us) { (void)us; }
inline void pinMode(uint8_t pin, uint8_t mode) { (void)pin; (void)mode; }
inline void digitalWrite(uint8_t pin, uint8_t value) { (void)pin; (void)value; }
inline int analogRead(uint8_t pin) { (void)pin; return fake::w().analog_raw; }
inline long map(long x, long in_min, long in_max, long out_min, long out_max) {
  return (x - in_min) * (out_max - out_min) / (in_max - in_min) + out_min;
}
'''

ESP32_ARDUINO_H = r'''
#pragma once
#include "Arduino.h"
// ESP32-only calls (arduino-esp32 core 2.x and 3.x)
typedef enum { ADC_0db, ADC_2_5db, ADC_6db, ADC_11db } adc_attenuation_t;
inline void analogSetAttenuation(adc_attenuation_t a) { (void)a; }
inline uint32_t analogReadMilliVolts(uint8_t pin) { (void)pin; return fake::w().analog_mv; }
#if ESP_ARDUINO_VERSION_MAJOR >= 3
inline bool ledcAttach(uint8_t pin, uint32_t freq, uint8_t resolution) { (void)pin; (void)freq; (void)resolution; return true; }
inline bool ledcWrite(uint8_t pin, uint32_t duty) { (void)pin; (void)duty; return true; }
#else
inline uint32_t ledcSetup(uint8_t channel, uint32_t freq, uint8_t resolution) { (void)channel; (void)freq; (void)resolution; return 0; }
inline void ledcAttachPin(uint8_t pin, uint8_t channel) { (void)pin; (void)channel; }
inline void ledcWrite(uint8_t channel, uint32_t duty) { (void)channel; (void)duty; }
#endif
'''

WIRE_H = r'''
#pragma once
#include "Arduino.h"
class TwoWire {
 public:
  bool begin(int sda = -1, int scl = -1, uint32_t frequency = 0) { (void)sda; (void)scl; (void)frequency; return true; }
};
extern TwoWire Wire;
'''

ADAFRUIT_GFX_H = r'''
#pragma once
#include "Arduino.h"
class Adafruit_GFX : public Print {};
'''

ADAFRUIT_SSD1306_H = r'''
#pragma once
#include "Adafruit_GFX.h"
#include "Wire.h"
#define SSD1306_SWITCHCAPVCC 0x02
#define SSD1306_WHITE 1
class Adafruit_SSD1306 : public Adafruit_GFX {
 public:
  Adafruit_SSD1306(uint8_t w, uint8_t h, TwoWire *twi = &Wire, int8_t rst_pin = -1,
                   uint32_t clkDuring = 400000UL, uint32_t clkAfter = 100000UL) {
    (void)w; (void)h; (void)twi; (void)rst_pin; (void)clkDuring; (void)clkAfter;
  }
  bool begin(uint8_t switchvcc = SSD1306_SWITCHCAPVCC, uint8_t i2caddr = 0, bool reset = true, bool periphBegin = true) {
    (void)switchvcc; (void)i2caddr; (void)reset; (void)periphBegin; return true;
  }
  void display() {}
  void clearDisplay() { fake::w().oled.clear(); }
  void setTextColor(uint16_t c) { (void)c; }
  void setTextSize(uint8_t s) { (void)s; }
  void setCursor(int16_t x, int16_t y) { (void)x; (void)y; }
  void drawLine(int16_t x0, int16_t y0, int16_t x1, int16_t y1, uint16_t color) { (void)x0; (void)y0; (void)x1; (void)y1; (void)color; }
 protected:
  void out(const char *c) override { fake::w().oled += c; fake::w().oled += "|"; }
};
'''

DHT_H = r'''
#pragma once
#include "Arduino.h"
#define DHT11 11
#define DHT22 22
class DHT {
 public:
  DHT(uint8_t pin, uint8_t type, uint8_t count = 6) { (void)pin; (void)type; (void)count; }
  void begin(uint8_t usec = 55) { (void)usec; }
  float readTemperature(bool S = false, bool force = false) { (void)S; (void)force; return fake::w().dht_temperature(); }
  float readHumidity(bool force = false) { (void)force; return fake::w().dht_humidity(); }
};
'''

ONEWIRE_H = r'''
#pragma once
#include "Arduino.h"
class OneWire {
 public:
  OneWire(uint8_t pin) { (void)pin; }
};
'''

DALLAS_H = r'''
#pragma once
#include "OneWire.h"
#define DEVICE_DISCONNECTED_C -127
class DallasTemperature {
 public:
  DallasTemperature(OneWire *w) { (void)w; }
  void begin() {}
  void setResolution(uint8_t r) { (void)r; }
  bool requestTemperatures() { fake::w().ds_requests++; return true; }
  float getTempCByIndex(uint8_t index) { (void)index; fake::w().ds_reads++; return fake::w().ds_temperature(); }
};
'''

WIFI_H = r'''
#pragma once
#include "Arduino.h"
typedef enum { WL_IDLE_STATUS = 0, WL_NO_SSID_AVAIL = 1, WL_CONNECTED = 3, WL_CONNECT_FAILED = 4,
               WL_CONNECTION_LOST = 5, WL_DISCONNECTED = 6 } wl_status_t;
class IPAddress {
 public:
  String toString() const { return String("10.0.0.2"); }
};
class WiFiClass {
 public:
  wl_status_t begin(const char *ssid, const char *passphrase = nullptr) { (void)ssid; (void)passphrase; return WL_DISCONNECTED; }
  wl_status_t status() { return fake::w().wifi_connected ? WL_CONNECTED : WL_DISCONNECTED; }
  IPAddress localIP() { return IPAddress(); }
  bool reconnect() { return true; }
};
extern WiFiClass WiFi;
'''

WIFICLIENT_H = r'''
#pragma once
#include "WiFi.h"
class WiFiClient {
 public:
  virtual ~WiFiClient() {}
};
'''

WIFICLIENTSECURE_H = r'''
#pragma once
#include "WiFiClient.h"
class WiFiClientSecure : public WiFiClient {
 public:
  void setInsecure() {}
  void setCACert(const char *rootCA) { (void)rootCA; }
};
'''

HTTPCLIENT_H = r'''
#pragma once
#include "WiFiClient.h"
class HTTPClient {
 public:
  bool begin(String url) { url_ = url.c_str(); return true; }
  bool begin(WiFiClient &client, String url) { (void)client; url_ = url.c_str(); return true; }
  void addHeader(const String &name, const String &value, bool first = false, bool replace = true) {
    (void)name; (void)value; (void)first; (void)replace;
  }
  int POST(String payload) { return send("POST", payload); }
  int PUT(String payload) { return send("PUT", payload); }
  int GET() { fake::w().now_ms += fake::w().http_delay_ms(url_); return fake::w().http_get_code; }
  String getString() { return String(""); }
  static String errorToString(int error) { return String(error); }
  void end() {}
 private:
  int send(const char *method, const String &payload) {
    fake::w().posts.push_back({method, url_, payload.c_str(), fake::w().now_ms});
    fake::w().now_ms += fake::w().http_delay_ms(url_);
    return 201;
  }
  std::string url_;
};
'''

# A small stand-in for ArduinoJson 7: it keeps what was assigned and writes it out again; it does not parse.
ARDUINOJSON_H = r'''
#pragma once
#include "Arduino.h"
#include <type_traits>
namespace stubjson {
struct Node {
  enum Kind { Null, Scalar, Object } kind = Null;
  std::string text;  // JSON text of a scalar
  std::vector<std::pair<std::string, std::shared_ptr<Node>>> items;
};
inline std::string dump(const Node &n) {
  if (n.kind == Node::Null) return "null";
  if (n.kind == Node::Scalar) return n.text;
  std::string out = "{";
  for (size_t i = 0; i < n.items.size(); i++) {
    if (i) out += ",";
    out += "\"" + n.items[i].first + "\":" + dump(*n.items[i].second);
  }
  return out + "}";
}
}  // namespace stubjson

class JsonVariant {
 public:
  JsonVariant() : node_(std::make_shared<stubjson::Node>()) {}
  explicit JsonVariant(std::shared_ptr<stubjson::Node> n) : node_(n) {}
  JsonVariant operator[](const char *key) {
    node_->kind = stubjson::Node::Object;
    for (auto &kv : node_->items) if (kv.first == key) return JsonVariant(kv.second);
    node_->items.push_back({key, std::make_shared<stubjson::Node>()});
    return JsonVariant(node_->items.back().second);
  }
  template <typename T> JsonVariant &operator=(const T &v) {
    node_->kind = stubjson::Node::Scalar;
    if constexpr (std::is_same<T, bool>::value) node_->text = v ? "true" : "false";
    else if constexpr (std::is_arithmetic<T>::value) { char b[64]; snprintf(b, sizeof b, "%g", (double)v); node_->text = b; }
    else node_->text = std::string("\"") + String(v).c_str() + "\"";
    return *this;
  }
  template <typename T> bool is() const { return node_->kind == stubjson::Node::Scalar && !node_->text.empty() && node_->text[0] == '"'; }
  template <typename T> T as() const { return strip().c_str(); }
  std::string strip() const { std::string t = node_->text; if (t.size() >= 2 && t[0] == '"') t = t.substr(1, t.size() - 2); return t; }
  std::shared_ptr<stubjson::Node> node_;
};
inline const char *operator|(const JsonVariant &v, const char *dflt) { static std::string keep; if (v.node_->kind != stubjson::Node::Scalar) return dflt; keep = v.strip(); return keep.c_str(); }
inline bool operator|(const JsonVariant &v, bool dflt) { return v.node_->kind == stubjson::Node::Scalar ? v.node_->text == "true" : dflt; }
inline int operator|(const JsonVariant &v, int dflt) { return v.node_->kind == stubjson::Node::Scalar ? atoi(v.node_->text.c_str()) : dflt; }

class JsonDocument : public JsonVariant {};

class DeserializationError {
 public:
  explicit operator bool() const { return true; }  // the stand-in never parses: always "an error"
};
inline DeserializationError deserializeJson(JsonDocument &doc, const String &input) { (void)doc; (void)input; return DeserializationError(); }
inline size_t serializeJson(const JsonDocument &doc, String &output) { output = String(stubjson::dump(*doc.node_).c_str()); return output.length(); }
'''

EEPROM_H = r'''
#pragma once
#include "Arduino.h"
class EEPROMClass {
 public:
  template <typename T> T &put(int address, const T &t) { (void)address; (void)t; static T keep; return keep; }
  template <typename T> T &get(int address, T &t) { (void)address; return t; }
};
extern EEPROMClass EEPROM;
'''

# Definitions of the globals the headers declare, compiled into every harness.
GLOBALS_CPP = r'''
#include "Arduino.h"
#include "Wire.h"
#include "WiFi.h"
#include "EEPROM.h"
HardwareSerial Serial;
TwoWire Wire;
WiFiClass WiFi;
EEPROMClass EEPROM;
'''

# The firmware is compiled as it is, with the real include lines: a stand-in secrets.h (placeholders only)
# is placed next to the copy of the firmware file. ESP32-only calls come through Arduino.h of the board.
HEADERS = {
    "Arduino.h": ARDUINO_H + "\n" + ESP32_ARDUINO_H.replace('#pragma once\n#include "Arduino.h"\n', ""),
    "Wire.h": WIRE_H,
    "Adafruit_GFX.h": ADAFRUIT_GFX_H,
    "Adafruit_SSD1306.h": ADAFRUIT_SSD1306_H,
    "DHT.h": DHT_H,
    "OneWire.h": ONEWIRE_H,
    "DallasTemperature.h": DALLAS_H,
    "WiFi.h": WIFI_H,
    "WiFiClient.h": WIFICLIENT_H,
    "WiFiClientSecure.h": WIFICLIENTSECURE_H,
    "HTTPClient.h": HTTPCLIENT_H,
    "ArduinoJson.h": ARDUINOJSON_H,
    "EEPROM.h": EEPROM_H,
    "secrets.h": '#define WIFI_SSID "YOUR_WIFI_NAME"\n#define WIFI_PASSWORD "YOUR_WIFI_PASSWORD"\n',
    "stub_globals.cpp": GLOBALS_CPP,
}


def write_stubs(directory):
    """Write the stand-in headers into a directory and return it as a Path."""
    directory = pathlib.Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    for name, text in HEADERS.items():
        (directory / name).write_text(text.lstrip("\n"), encoding="utf-8")
    return directory


def stage_firmware(directory, source, name=None):
    """Copy a firmware file next to the stand-in headers (so its #include "secrets.h" finds the stand-in
    and never a real secrets.h) and return the path of the copy."""
    directory = pathlib.Path(directory)
    target = directory / (name or pathlib.Path(source).name)
    shutil.copyfile(ROOT / source, target)
    return target


def syntax_check(directory, path, *extra):
    """g++ -fsyntax-only on a staged firmware file; returns (returncode, output)."""
    run = subprocess.run([GXX, "-std=gnu++17", "-fsyntax-only", "-x", "c++", f"-I{directory}", *extra, str(path)],
                         capture_output=True, text=True, timeout=120)
    return run.returncode, run.stdout + run.stderr


@unittest.skipUnless(GXX, "needs g++")
class StubsCompileTests(unittest.TestCase):
    """The stand-ins are complete: the firmware as committed compiles against them."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp())
        cls.stubs = write_stubs(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def check(self, source, *extra):
        path = stage_firmware(self.stubs, source)
        code, output = syntax_check(self.stubs, path, *extra)
        self.assertEqual(code, 0, f"{source} does not compile against the stand-in headers:\n{output}")

    def test_monitoring_cpp_compiles(self):
        self.check("monitoring.cpp")

    def test_scripts_monitoring_cpp_compiles(self):
        self.check("scripts/monitoring.cpp")

    def test_turntable_compiles(self):
        self.check("turntable/turntable.ino")

    def test_box_fans_compiles_for_both_esp32_cores(self):
        for core in (2, 3):
            with self.subTest(core=core):
                path = stage_firmware(self.stubs, "box_fans/box_fans.ino", "box_fans_core.cpp")
                code, output = syntax_check(self.stubs, path, f"-DESP_ARDUINO_VERSION_MAJOR={core}")
                self.assertEqual(code, 0, f"box_fans.ino does not compile for core {core}:\n{output}")


if __name__ == "__main__":
    if len(sys.argv) == 2:
        print(write_stubs(sys.argv[1]))
    else:
        unittest.main()
