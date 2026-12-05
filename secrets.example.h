// Wi-Fi settings of the ESP32 climate monitor (monitoring.cpp).
//
// Copy this file to secrets.h next to monitoring.cpp and put the real values there:
//   cp secrets.example.h secrets.h
// secrets.h is git-ignored (.gitignore): never write the real name or password into a file that is
// committed. The board must join the same Wi-Fi network as the Raspberry Pi.
#pragma once

#define WIFI_SSID      "YOUR_WIFI_NAME"
#define WIFI_PASSWORD  "YOUR_WIFI_PASSWORD"
