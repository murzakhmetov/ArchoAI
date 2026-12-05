// Wi-Fi settings of the Box unit (box_fans.ino).
//
// Copy this file to secrets.h next to box_fans.ino and put the real values there:
//   cp box_fans/secrets.example.h box_fans/secrets.h
// secrets.h is git-ignored (.gitignore): never write the real name or password into a file that is
// committed.
#pragma once

#define WIFI_SSID      "YOUR_WIFI_NAME"
#define WIFI_PASSWORD  "YOUR_WIFI_PASSWORD"

// Only when the Firebase database rules require auth: an ID token or database secret.
// #define FIREBASE_AUTH  "YOUR_FIREBASE_AUTH"
