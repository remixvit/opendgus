#pragma once
#include <Arduino.h>
#include <WiFi.h>

// Call only from dwinUserLoop (the bridge owns Wi-Fi mode, secrets and NVS).
namespace BridgeWifi {
enum class Job { idle, busy, done, failed };
struct Network { String ssid; int32_t rssi; bool secured; };
struct Status {
  bool sta, ap;
  String ssid, apSsid;
  IPAddress ip, gateway, apIp;
  int32_t rssi, apChannel;
  uint8_t apClients;
};
Status status();
bool scan();                      // async; successful results replace previous list
Job scanState();
unsigned count();                 // up to 20 unique named networks, strongest first
bool result(unsigned index, Network &out);
bool join(const String &ssid, const String &password); // async; never logs password
Job joinState();                   // done = DHCP acquired AND credentials saved
bool setAP(bool enabled);         // toggles AP only; does not switch off STA
}
