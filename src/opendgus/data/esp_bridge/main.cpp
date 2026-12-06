#include <Arduino.h>
#include <Preferences.h>
#include <Update.h>
#include <WebServer.h>
#include <WiFi.h>
#include <esp_mac.h>
#if __has_include("project_name.h")
#include "project_name.h"
#else
#define DGUS_PROJECT_HOST "opendgus"
#endif
#include "wifi/APPortal.h"
#include "BridgeWifi.h"
#if __has_include("vars.h")
#include "vars.h"
#endif
#include "wifi/WiFiConnect.h"
#include <cJSON.h>
#include <esp_ota_ops.h>
#include <esp_system.h>
#include <mbedtls/md.h>
#include <memory>

// An optional src/controller.cpp can override these weak entry points. The user
// loop gets UART1 only while the bridge owns no network session and after no
// interrupted DWIN write; nullptr means the display UART is unavailable.
void __attribute__((weak)) dwinUserSetup() {}
void __attribute__((weak)) dwinUserLoop(HardwareSerial *display) { (void)display; }

namespace {
#if CONFIG_IDF_TARGET_ESP32S3
constexpr char chip[] = "esp32s3";
constexpr uint16_t chipId = 9;
#else
constexpr char chip[] = "esp32c3";
constexpr uint16_t chipId = 5;
#endif
constexpr unsigned blockBytes = 32768;
constexpr unsigned maxBlocks = 1024;
constexpr unsigned ioTimeout = 12000;
uint8_t payload[blockBytes];
struct Config {
  uint32_t version, baud;
  char ssid[33], password[65];
  uint8_t key[32];
  int8_t rx, tx;
  uint8_t flashMb;
};
Config cfg{};
Preferences prefs;
HardwareSerial dwin(1);
WiFiServer listener(8267);
APPortal portal(DGUS_PROJECT_HOST "-setup");
WiFiConnect wifi;
WebServer dashboard(80);
WiFiClient conn;
bool paired = false, serving = false, setupAP = false;
bool portalSaved = false, portalClose = false, localAP = false, suppressSetup = false;
bool dashboardOn = false;
BridgeWifi::Job scanJob = BridgeWifi::Job::idle, joinJob = BridgeWifi::Job::idle;
BridgeWifi::Network scanResults[20];
unsigned foundNetworks = 0;
Config pending{};
uint32_t joiningAt = 0, scanAt = 0;
uint32_t retryAt = 0, portalSavedAt = 0, activityAt = 0;
char challenge[33], serialLine[384];
unsigned serialLength = 0;
bool discardSerial = false;
enum class Mode { idle, display, ota };
Mode mode = Mode::idle;
uint16_t blocks[maxBlocks];
unsigned blockCount = 0, blockPos = 0, otaTotal = 0, otaPos = 0;
bool recoveryNeeded = false, reboot = false;

using Json = std::unique_ptr<cJSON, decltype(&cJSON_Delete)>;
Json parse(const char *s, size_t n) {
  const char *end = nullptr;
  return Json(cJSON_ParseWithLengthOpts(s, n + 1, &end, true), cJSON_Delete);
}
bool fields(cJSON *obj, const char *const *names, unsigned count) {
  if (!cJSON_IsObject(obj)) return false;
  unsigned seen = 0;
  for (const cJSON *f = obj->child; f; f = f->next) {
    unsigned i = 0;
    while (i < count && strcmp(f->string, names[i])) ++i;
    if (i == count || (seen & (1u << i))) return false;
    seen |= 1u << i;
  }
  return seen == (1u << count) - 1;
}
cJSON *field(cJSON *obj, const char *name) { return cJSON_GetObjectItemCaseSensitive(obj, name); }
const char *str(cJSON *obj, const char *name) {
  return cJSON_GetStringValue(field(obj, name));
}
bool number(cJSON *n, unsigned &out, unsigned max = 0x7fffffff) {
  if (!cJSON_IsNumber(n) || !(n->valuedouble >= 0 && n->valuedouble <= max)) return false;
  out = static_cast<unsigned>(n->valuedouble);
  return n->valuedouble == out;
}
int nibble(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  return -1;
}
bool fromHex(const char *p, uint8_t *out, size_t len) {
  if (!p || strlen(p) != len * 2) return false;
  for (size_t i = 0; i < len; ++i) {
    int hi = nibble(p[2*i]), lo = nibble(p[2*i+1]);
    if (hi < 0 || lo < 0) return false;
    out[i] = (hi << 4) | lo;
  }
  return true;
}
void nonce() {
  uint8_t raw[16];
  esp_fill_random(raw, sizeof(raw));
  for (unsigned i = 0; i < sizeof(raw); ++i) snprintf(challenge + 2*i, 3, "%02x", raw[i]);
}
bool equal(const uint8_t *a, const uint8_t *b) {
  volatile uint8_t diff = 0;
  for (unsigned i = 0; i < 32; ++i) diff = diff | (a[i] ^ b[i]);
  return diff == 0;
}
bool pins(unsigned pin) {
#if CONFIG_IDF_TARGET_ESP32S3
  return (pin >= 1 && pin <= 18) || (pin >= 39 && pin <= 44);
#else
  return pin == 0 || pin == 1 || (pin >= 3 && pin <= 7) || pin == 10;
#endif
}
bool baudAllowed(unsigned v) { return v == 9600 || v == 57600 || v == 115200 || v == 921600; }
bool configured() { return cfg.flashMb != 0; }
void provision(char *line, unsigned len) {
  if (!strcmp(line, "status")) {
    Serial.printf("%s Wi-Fi: %s, IP: %s, DWIN: %s\n", chip, serving ? "online" : "offline",
        WiFi.localIP().toString().c_str(), configured() ? "configured" : "disabled");
    if (setupAP) Serial.printf("Portal: %s http://192.168.4.1/\n", WiFi.softAPSSID().c_str());
    return;
  }
  if (!strcmp(line, "pair")) {
    if (paired && serving) {
      Serial.printf("PAIR %s ", WiFi.localIP().toString().c_str());
      for (uint8_t b : cfg.key) Serial.printf("%02x", b);
      Serial.println();
    } else Serial.println("Pairing requires Wi-Fi");
    return;
  }
  if (mode != Mode::idle) { Serial.println("Busy"); return; }
  if (strstr(line, "\\u0000")) { Serial.println("Invalid USB configuration"); return; }
  auto j = parse(line, len);
  Config next{};
  const char *const keys[] = {"ssid","password","key","rx","tx","baud","flash_mb"};
  if (!fields(j.get(), keys, 7)) { Serial.println("Invalid USB configuration fields"); return; }
  const char *ssid = str(j.get(),"ssid"), *pass = str(j.get(),"password");
  unsigned rx, tx, baud, mb;
  if (!ssid || !*ssid || strlen(ssid) > 32 || !pass || strlen(pass) > 64 ||
      !fromHex(str(j.get(),"key"), next.key, 32) ||
      !number(field(j.get(),"rx"),rx,255) || !number(field(j.get(),"tx"),tx,255) ||
      !number(field(j.get(),"baud"),baud) || !number(field(j.get(),"flash_mb"),mb,32) ||
      (mb != 0 && (rx == tx || !pins(rx) || !pins(tx) || !baudAllowed(baud) ||
       (mb != 8 && mb != 16 && mb != 32)))) {
    Serial.println("Invalid USB configuration values"); return;
  }
  bool novelKey = false;
  for (uint8_t b : next.key) novelKey |= b != 0;
  if (!novelKey) { Serial.println("Pairing key must be random"); return; }
  next.version = 1;
  strcpy(next.ssid, ssid);
  strcpy(next.password, pass);
  next.rx = mb ? rx : -1;
  next.tx = mb ? tx : -1;
  next.baud = mb ? baud : 0;
  next.flashMb = mb;
  if (prefs.putBytes("settings", &next, sizeof(next)) != sizeof(next)) {
    Serial.println("Cannot save configuration"); return;
  }
  Serial.println("Configuration saved; restarting");
  delay(250);
  ESP.restart();
}
void usb() {
  while (Serial.available()) {
    int c = Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      if (!discardSerial && serialLength) {
        serialLine[serialLength] = 0;
        provision(serialLine, serialLength);
      }
      memset(serialLine, 0, sizeof(serialLine));
      serialLength = 0;
      discardSerial = false;
    } else if (!discardSerial && c >= 32 && serialLength < sizeof(serialLine)-1) {
      serialLine[serialLength++] = c;
    } else discardSerial = true;
  }
}

uint32_t left(uint32_t start, uint32_t limit) {
  uint32_t elapsed = millis() - start;
  return elapsed < limit ? limit - elapsed : 0;
}
bool linkUp() { return conn.connected() && WiFi.status() == WL_CONNECTED; }
bool uartRead(uint8_t &v, uint32_t start, uint32_t timeout) {
  do {
    int b = dwin.read();
    if (b >= 0) { v = b; return true; }
    delay(1);
  } while (left(start, timeout) && linkUp());
  return false;
}
bool receive(uint8_t cmd, uint16_t vp, uint16_t *word, unsigned words = 1) {
  uint8_t b, len, body[255];
  uint32_t start = millis();
  while (left(start, 1000) && linkUp()) {
    if (!uartRead(b,start,1000)) break;
    if (b != 0x5a) continue;
    if (!uartRead(b,start,1000) || b != 0xa5) continue;
    if (!uartRead(len,start,1000)) break;
    for (unsigned i = 0; i < len; ++i) if (!uartRead(body[i],start,1000)) return false;
    if (!len || body[0] != cmd) continue;
    if (cmd == 0x82 && len == 3 && body[1] == 'O' && body[2] == 'K') return true;
    if (cmd == 0x83 && word && len == 4 + 2 * words && body[1] == (vp >> 8) &&
        body[2] == (vp & 255) && body[3] == words) {
      for (unsigned i = 0; i < words; ++i) word[i] = (body[4 + 2*i] << 8) | body[5 + 2*i];
      return true;
    }
  }
  return false;
}
bool writeVp(uint16_t vp, const uint8_t *data, unsigned n, bool ack = true) {
  uint8_t frame[246] = {0x5a,0xa5,uint8_t(n+3),0x82,uint8_t(vp >> 8),uint8_t(vp)};
  memcpy(frame+6,data,n);
  if (dwin.write(frame,n+6) != n+6) return false;
  return !ack || receive(0x82,vp,nullptr);
}
bool readVps(uint16_t vp, uint16_t *out, uint8_t words) {
  const uint8_t req[] = {0x5a,0xa5,4,0x83,uint8_t(vp >> 8),uint8_t(vp),words};
  return dwin.write(req,sizeof(req)) == sizeof(req) && receive(0x83,vp,out,words);
}
bool readVp(uint16_t vp, uint16_t &word) {
  return readVps(vp,&word,1);
}
bool magicVp(uint16_t vp, bool ack = true) {
  const uint8_t words[] = {0x55,0xaa,0x5a,0xa5};
  return writeVp(vp,words,sizeof(words),ack);
}
void abortSession() {
  if (mode == Mode::ota) Update.abort();
  if (mode == Mode::display && !recoveryNeeded) {
    const uint8_t resume[4] = {};
    writeVp(0xfc,resume,sizeof(resume),false);
  }
  mode = Mode::idle;
}
bool flashBlock(unsigned block) {
  for (unsigned offset=0; offset<blockBytes; offset+=240) {
    if (!linkUp() || !writeVp(0x8000+offset/2,payload+offset,min(240u,blockBytes-offset))) return false;
  }
  if (!linkUp()) return false;
  const uint8_t args[] = {0x5a,2,uint8_t(block >> 8),uint8_t(block),0x80,0,0x17,0x70,0,0,0,0};
  recoveryNeeded = true;
  if (!writeVp(0xaa,args,sizeof(args))) return false;
  uint32_t start = millis();
  uint16_t value;
  do {
    if (!readVp(0xaa,value)) return false;
    if ((value >> 8) != 0x5a) return true;
    delay(20);
  } while (left(start,5000));
  return false;
}
unsigned otaCapacity() {
  auto *p = esp_ota_get_next_update_partition(nullptr);
  return p ? p->size : 0;
}
const char *operate(const char *op, unsigned index, unsigned length, char *extra, unsigned extraLen) {
  auto is = [&](const char *s) { return !strcmp(op,s); };
  if (is("info") && !index && !length) {
    snprintf(extra,extraLen,",\"chip\":\"%s\",\"dwin_configured\":%s,\"flash_mb\":%u,\"baud\":%lu,\"ota_max_bytes\":%u",
        chip, configured() ? "true":"false", cfg.flashMb, (unsigned long)cfg.baud, otaCapacity());
    const size_t featureOffset = strlen(extra);
    snprintf(extra+featureOffset,extraLen-featureOffset,",\"dwin_control\":true");
    if (configured() && mode == Mode::idle) {
      uint16_t version, page;
      if (readVp(0x000f,version) && version && version != 0xffff) {
        size_t used = strlen(extra);
        snprintf(extra+used,extraLen-used,",\"dwin_version\":%u",version);
        if (readVp(0x0014,page)) {
          used = strlen(extra);
          snprintf(extra+used,extraLen-used,",\"dwin_page\":%u",page);
        }
      }
    }
    return nullptr;
  }
  if ((is("dwin_page") || is("dwin_rtc")) && !length && mode == Mode::idle) {
    if (!configured()) return "DWIN unconfigured";
    if (recoveryNeeded) return "DWIN needs upload recovery";
    if (is("dwin_rtc")) {
      if (index) return "Invalid RTC request";
      uint16_t words[4] = {};
      if (!readVps(0x0010,words,4)) return "DWIN RTC did not respond";
      snprintf(extra,extraLen,",\"rtc_words\":[%u,%u,%u,%u]",
               (unsigned)words[0], (unsigned)words[1], (unsigned)words[2], (unsigned)words[3]);
      return nullptr;
    }
    if (index > 999) return "Invalid DWIN page";
    const uint8_t page[] = {0x5a,0x01,uint8_t(index >> 8),uint8_t(index)};
    if (!writeVp(0x0084,page,sizeof(page),false)) return "DWIN page write failed";
    const uint32_t start = millis();
    uint16_t active;
    do {
      if (readVp(0x0014,active) && active == index) {
        snprintf(extra,extraLen,",\"dwin_page\":%u",index);
        return nullptr;
      }
      delay(25);
    } while (left(start,1200) && linkUp());
    return "DWIN page not confirmed";
  }
  if (is("abort") && !index && !length) { abortSession(); return nullptr; }
  if (is("dwin_begin") && !index && length && mode == Mode::idle) {
    if (!configured()) return "DWIN unconfigured";
    if (scanJob == BridgeWifi::Job::busy || joinJob == BridgeWifi::Job::busy)
      return "Wi-Fi operation active; retry display upload after it finishes";
    if (length == blockBytes || memchr(payload,0,length)) return "Invalid block manifest";
    payload[length] = 0;
    auto j = parse(reinterpret_cast<const char*>(payload),length);
    const char *const keys[] = {"flash_mb","blocks"};
    unsigned mb;
    if (!fields(j.get(),keys,2) || !number(field(j.get(),"flash_mb"),mb,32) ||
        mb != cfg.flashMb) return "Display flash size mismatch";
    cJSON *arr = field(j.get(),"blocks");
    if (!cJSON_IsArray(arr)) return "Invalid block manifest";
    bool seen[maxBlocks] = {};
    blockCount = blockPos = 0;
    for (auto *entry = arr->child; entry; entry = entry->next) {
      unsigned block;
      if (!number(entry,block,mb*32-1) || block < 13*8 || seen[block]) return "Invalid DWIN block list";
      seen[block] = true;
      blocks[blockCount++] = block;
    }
    if (!blockCount) return "Empty block list";
    while (dwin.available()) dwin.read();
    uint16_t version;
    if (!readVp(0x000f,version) || !version || version == 0xffff) return "DWIN UART did not identify display";
    mode = Mode::display;
    if (!magicVp(0xfc)) return "DWIN pause not acknowledged";
    if (cfg.baud != 921600) delay(2000);
    return nullptr;
  }
  if (is("dwin_block") && mode == Mode::display) {
    if (length != blockBytes || blockPos >= blockCount || blocks[blockPos] != index) return "Unexpected DWIN block";
    if (!flashBlock(index)) return "DWIN block write failed; retry whole package";
    ++blockPos;
    snprintf(extra,extraLen,",\"index\":%u",index);
    return nullptr;
  }
  if (is("dwin_finish") && !index && !length && mode == Mode::display) {
    if (blockPos != blockCount) return "DWIN blocks missing";
    if (!magicVp(0x0004,false)) return "DWIN reset command failed";
    dwin.flush();
    mode = Mode::idle;
    recoveryNeeded = false;
    return nullptr;
  }
  if (is("ota_begin") && !length && index >= 24 && mode == Mode::idle) {
    if (index > otaCapacity() || !Update.begin(index,U_FLASH)) return "OTA image does not fit";
    mode = Mode::ota;
    otaTotal = index; otaPos = 0;
    return nullptr;
  }
  if (is("ota_block") && length && mode == Mode::ota) {
    if (index != otaPos || length > otaTotal-otaPos) return "Unexpected OTA block";
    if (!otaPos && (length < 24 || payload[0] != 0xe9 || (payload[12] | (payload[13]<<8)) != chipId))
      return "Wrong ESP image or chip";
    if (Update.write(payload,length) != length) return "OTA flash write failed";
    otaPos += length;
    snprintf(extra,extraLen,",\"index\":%u",index);
    return nullptr;
  }
  if (is("ota_finish") && !index && !length && mode == Mode::ota) {
    if (otaPos != otaTotal || !Update.end(false)) return "OTA validation failed";
    mode = Mode::idle;
    reboot = true;
    return nullptr;
  }
  return "Unexpected operation";
}
bool readExact(uint8_t *output, unsigned n, uint32_t start) {
  unsigned pos = 0;
  while (pos < n && left(start,ioTimeout) && linkUp()) {
    if (conn.available()) {
      int got = conn.read(output+pos,n-pos);
      if (got > 0) pos += got;
    } else delay(1);
  }
  return pos == n;
}
void respond(const char *err, const char *extra = "") {
  nonce();
  if (err) conn.printf("{\"ok\":false,\"challenge\":\"%s\",\"error\":\"%s\"}\n",challenge,err);
  else conn.printf("{\"ok\":true,\"challenge\":\"%s\"%s}\n",challenge,extra);
}
bool request() {
  char line[385], b = 0;
  unsigned count = 0, index, length;
  uint32_t start = millis();
  do {
    if (count == sizeof(line)-1 || !readExact(reinterpret_cast<uint8_t*>(&b),1,start)) return false;
    if (b == '\n') break;
    if (b < 32 || b > 126) return false;
    line[count++] = b;
  } while (true);
  line[count] = 0;
  // Headers have only scalar fields; reject nesting before cJSON allocates.
  if (strstr(line, "\\u0000") || strchr(line, '[') || strchr(line+1,'{')) return false;
  auto j = parse(line,count);
  const char *const keys[] = {"op","index","length","sha256","mac"};
  if (!fields(j.get(),keys,5)) return false;
  const char *op = str(j.get(),"op"), *sha = str(j.get(),"sha256");
  uint8_t expectedHash[32], expectedMAC[32], actual[32];
  if (!op || !*op || strlen(op)>20 || strspn(op,"abcdefghijklmnopqrstuvwxyz_")!=strlen(op) ||
      !number(field(j.get(),"index"),index) ||
      !number(field(j.get(),"length"),length,blockBytes) ||
      !fromHex(sha,expectedHash,32) || !fromHex(str(j.get(),"mac"),expectedMAC,32)) return false;
  char auth[140];
  int size = snprintf(auth,sizeof(auth),"%s\n%s\n%u\n%u\n%s",challenge,op,index,length,sha);
  auto *md = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
  if (size < 0 || size >= sizeof(auth) || !md ||
      mbedtls_md_hmac(md,cfg.key,sizeof(cfg.key),reinterpret_cast<uint8_t*>(auth),size,actual) ||
      !equal(expectedMAC,actual)) {
    respond("Authentication failed"); return false;
  }
  if (!readExact(payload,length,millis()) || !linkUp()) return false;
  if (mbedtls_md(md,payload,length,actual) || !equal(expectedHash,actual)) {
    respond("Payload SHA256 mismatch"); return false;
  }
  char extra[250] = {};
  const char *error = operate(op,index,length,extra,sizeof(extra));
  respond(error,extra);
  return !error;
}
void boardDefaults(Config &value) {
#if CONFIG_IDF_TARGET_ESP32S3
  value.rx = 2; value.tx = 1;
#else
  value.rx = 4; value.tx = 5;
#endif
#if defined(DGUS_BAUD) && defined(DGUS_FLASH_MB)
  value.baud = DGUS_BAUD;
  value.flashMb = DGUS_FLASH_MB;
#else
  value.baud = 115200;
  value.flashMb = 8;
#endif
}
void deviceName(char *out, size_t length, bool setup = false) {
  uint8_t mac[6] = {};
  if (esp_read_mac(mac, ESP_MAC_WIFI_STA) != ESP_OK) {
    const uint64_t efuse = ESP.getEfuseMac();
    for (size_t i = 0; i < sizeof(mac); ++i) mac[i] = uint8_t(efuse >> (8 * i));
  }
  snprintf(out, length, "%s%s-%02x%02x%02x", DGUS_PROJECT_HOST,
           setup ? "-setup" : "", (unsigned)mac[3], (unsigned)mac[4], (unsigned)mac[5]);
}

void setupMode() {
  char name[33];
  deviceName(name, sizeof(name), true);
  portalSaved = portalClose = false;
  portal.setName(name);
  setupAP = portal.begin();
  retryAt = millis();
  if (setupAP) Serial.printf("Setup AP: %s http://192.168.4.1/\n", name);
}
void connectWifi() {
  if (localAP) wifi.beginSTA(cfg.ssid,cfg.password);
  else wifi.begin(cfg.ssid,cfg.password);
  retryAt = millis();
}
void acceptedWiFi(const String &ssid, const String &password) {
  Config next = cfg;
  if (!paired) {
    next.version = 1;
    esp_fill_random(next.key, sizeof(next.key));

  }
  strlcpy(next.ssid, ssid.c_str(), sizeof(next.ssid));
  strlcpy(next.password, password.c_str(), sizeof(next.password));
  if (prefs.putBytes("settings", &next, sizeof(next)) != sizeof(next)) {
    Serial.println("Cannot save Wi-Fi; restarting");
    ESP.restart();
    return;
  }
  cfg = next;
  paired = true;
  portalSaved = true;
  portalSavedAt = millis();
}
// All Wi-Fi jobs are polled between controller ticks, never in the upload path.
void pollScan() {
  if (scanJob != BridgeWifi::Job::busy) return;
  int16_t n = WiFi.scanComplete();
  if (n == WIFI_SCAN_RUNNING && left(scanAt, 12000)) return;
  foundNetworks = 0;
  if (n >= 0) {
    for (int i = 0; i < n; ++i) {
      String ssid = WiFi.SSID(i);
      if (ssid.isEmpty()) continue;
      int32_t rssi = WiFi.RSSI(i);
      unsigned old = 0;
      while (old < foundNetworks && scanResults[old].ssid != ssid) ++old;
      if (old < foundNetworks) {
        if (scanResults[old].rssi >= rssi) continue;
        for (unsigned j = old; j+1 < foundNetworks; ++j) scanResults[j] = scanResults[j+1];
        --foundNetworks;
      }
      unsigned pos = 0;
      while (pos < foundNetworks && scanResults[pos].rssi >= rssi) ++pos;
      if (pos >= 20) continue;
      if (foundNetworks < 20) ++foundNetworks;
      for (unsigned j = foundNetworks-1; j > pos; --j) scanResults[j] = scanResults[j-1];
      scanResults[pos] = {ssid,rssi,WiFi.encryptionType(i) != WIFI_AUTH_OPEN};
    }
  }
  WiFi.scanDelete();
  scanJob = n >= 0 ? BridgeWifi::Job::done : BridgeWifi::Job::failed;
}
void pollJoin() {
  if (joinJob != BridgeWifi::Job::busy) return;
  if (WiFi.status() == WL_CONNECTED && WiFi.localIP() != IPAddress() && WiFi.SSID() == pending.ssid) {
    if (prefs.putBytes("settings", &pending, sizeof(pending)) == sizeof(pending)) {
      cfg = pending;
      memset(&pending,0,sizeof(pending));
      paired = true;
      joinJob = BridgeWifi::Job::done;
      return;
    }
  } else if (left(joiningAt, 20000)) return;
  memset(&pending,0,sizeof(pending));
  joinJob = BridgeWifi::Job::failed;
  WiFi.disconnect(false,false);
  if (paired) connectWifi();
  else if (!suppressSetup && !localAP) setupMode();
}
// An accepted bridge owns the UART and foreground loop until close/abort.
void serviceBridgeSession() {
  const bool linked = linkUp();
  if (linked && !conn.available() && left(activityAt,ioTimeout)) return;
  if (!linked || !left(activityAt,ioTimeout) || !request() || reboot) {
    abortSession();
    conn.stop();
  }
  activityAt = millis();
  if (reboot) { delay(300); ESP.restart(); }
}

void network() {
  if (conn || mode != Mode::idle) {
    serviceBridgeSession();
    return;
  }
  if (setupAP) {
    pollScan();
    portal.loop();
    if (portalSaved && (portalClose || !left(portalSavedAt,60000))) {
      portal.stop();
      setupAP = false;
      WiFi.mode(WIFI_STA);
    }
    return;
  }
  pollScan();
  pollJoin();
  if (setupAP) return;
  if (joinJob != BridgeWifi::Job::busy) wifi.loop();
  const bool wlan = paired && WiFi.status() == WL_CONNECTED && WiFi.localIP() != IPAddress()
                    && joinJob != BridgeWifi::Job::busy;
  if (wlan || localAP) {
    if (!dashboardOn) { dashboard.begin(); dashboardOn = true; }
    if (mode == Mode::idle) dashboard.handleClient();
  } else if (dashboardOn) { dashboard.stop(); dashboardOn = false; }
  if (wlan) {
    if (!serving) {
      listener.begin(); serving = true;
      Serial.printf("LAN: %s:%u\n",WiFi.localIP().toString().c_str(),8267);
    }
    if (!conn) {
      // A dropped TCP session never carries a partially written transaction into the next one.
      abortSession();
      conn.stop();
      conn = listener.accept();
      if (!conn) return;
      if (conn.localIP() != WiFi.localIP()) { conn.stop(); return; }
      conn.setNoDelay(true);
      activityAt = millis();
      nonce();
      conn.printf("{\"protocol\":1,\"challenge\":\"%s\",\"chip\":\"%s\"}\n",challenge,chip);
    }
    serviceBridgeSession();
  } else {
    if (serving) {
      abortSession(); conn.stop(); listener.end(); serving=false;
      retryAt = millis();
    }
    if (!left(retryAt,20000) && joinJob != BridgeWifi::Job::busy && scanJob != BridgeWifi::Job::busy) {
      if (paired) connectWifi();
      else if (!suppressSetup && !localAP) setupMode();
    }
  }
}
}
namespace BridgeWifi {
Status status() {
  const bool sta = WiFi.status() == WL_CONNECTED && WiFi.localIP() != IPAddress() && joinJob != Job::busy;
  const bool ap = setupAP || localAP;
  return {sta,ap,sta ? WiFi.SSID() : String(), ap ? WiFi.softAPSSID() : String(), sta ? WiFi.localIP() : IPAddress(),
          sta ? WiFi.gatewayIP() : IPAddress(), ap ? WiFi.softAPIP() : IPAddress(),
          sta ? WiFi.RSSI() : 0, ap ? WiFi.channel() : 0, ap ? WiFi.softAPgetStationNum() : uint8_t(0)};
}
bool scan() {
  if (mode != Mode::idle || conn || scanJob == Job::busy || joinJob == Job::busy || (setupAP && portal.connecting())) return false;
  // Preserve AP and STA; the ESP's radio can scan only if STA is enabled.
  if (setupAP || localAP) WiFi.mode(WIFI_AP_STA);
  else WiFi.mode(WIFI_STA);
  scanAt = millis();
  int n = WiFi.scanNetworks(true,true,false,100);
  scanJob = n == WIFI_SCAN_RUNNING || n >= 0 ? Job::busy : Job::failed;
  return scanJob == Job::busy;
}
Job scanState() { return scanJob; }
unsigned count() { return foundNetworks; }
bool result(unsigned index, Network &out) {
  if (index >= foundNetworks || scanJob == Job::busy) return false;
  out = scanResults[index]; return true;
}
bool join(const String &ssid, const String &password) {
  if (mode != Mode::idle || conn || scanJob == Job::busy || joinJob == Job::busy ||
      (setupAP && portal.connecting()) || ssid.isEmpty() || ssid.length() > 32 ||
      password.length() > 64 || strlen(ssid.c_str()) != ssid.length() ||
      strlen(password.c_str()) != password.length()) return false;
  if (setupAP) {
    portal.stop(); setupAP = portalSaved = portalClose = false;
  }
  pending = cfg;
  if (!paired) {
    pending.version = 1;
    esp_fill_random(pending.key, sizeof(pending.key));
  }
  strlcpy(pending.ssid,ssid.c_str(),sizeof(pending.ssid));
  strlcpy(pending.password,password.c_str(),sizeof(pending.password));
  joinJob = Job::busy;
  joiningAt = millis();
  WiFi.disconnect(false,false);
  if (localAP) wifi.beginSTA(pending.ssid,pending.password);
  else wifi.begin(pending.ssid,pending.password);
  return true;
}
Job joinState() { return joinJob; }
bool setAP(bool enabled) {
  if (mode != Mode::idle || conn || joinJob == Job::busy || scanJob == Job::busy ||
      (setupAP && portal.connecting())) return false;
  if (enabled && (setupAP || localAP)) return true;
  if (!enabled) {
    if (setupAP) { portal.stop(); setupAP = portalSaved = portalClose = false; }
    if (localAP) WiFi.softAPdisconnect(true);
    localAP = false;
    suppressSetup = true;
    WiFi.mode(WIFI_STA);
    return true;
  }
  char name[33];
  deviceName(name, sizeof(name));
  WiFi.mode(WIFI_AP_STA);
  localAP = WiFi.softAP(name,nullptr,1,false,1);
  if (!localAP) WiFi.mode(WIFI_STA);
  return localAP;
}
}

void setup() {
  Serial.begin(115200);
  char hostname[33];
  deviceName(hostname, sizeof(hostname));
  WiFi.setHostname(hostname);
  if (prefs.begin("opendgus",false) && prefs.getBytesLength("settings") == sizeof(cfg) &&
      prefs.getBytes("settings",&cfg,sizeof(cfg)) == sizeof(cfg) && cfg.version == 1) {
    paired = true;
  } else {
    cfg = {}; boardDefaults(cfg);
  }
  if (configured()) dwin.begin(cfg.baud,SERIAL_8N1,cfg.rx,cfg.tx);
  WiFi.persistent(false);
  WiFi.setAutoReconnect(true);
  portal.onConnect(acceptedWiFi);
  portal.onClose([]() { portalClose = true; });
  dashboard.on("/", HTTP_GET, []() {
    dashboard.send(200,"text/html; charset=utf-8",
      "<!doctype html><meta name=viewport content='width=device-width,initial-scale=1'>"
      "<meta charset=utf-8><title>OpenDGUS ESP32</title><h1>OpenDGUS ESP32</h1>"
      "<p>ESP32 is connected. Use OpenDGUS_Ru to check the display or upload a project.</p>"
      "<p><a href='/api/status'>Status JSON</a></p>");
  });
  dashboard.on("/api/status", HTTP_GET, []() {
    String json = String("{\"chip\":\"") + chip + "\",\"ip\":\"" +
      WiFi.localIP().toString() + "\",\"uart_configured\":" +
      (configured() ? "true}" : "false}");
    dashboard.send(200,"application/json",json);
  });
  if (paired) connectWifi(); else setupMode();
  dwinUserSetup();
}
void loop() {
  if (mode == Mode::idle && !conn) usb();
  network();
  if (mode == Mode::idle && !conn) dwinUserLoop(configured() && !recoveryNeeded ? &dwin : nullptr);
  delay(2);
}
