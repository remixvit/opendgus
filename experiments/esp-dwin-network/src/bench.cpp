// Dry-run bench only: this firmware has no DWIN UART or flash-write path.
#include <Arduino.h>
#include <LittleFS.h>
#include <WebServer.h>
#include <WiFi.h>
#include <esp_system.h>
#include <mbedtls/sha256.h>

namespace {
constexpr char kStaged[] = "/dwin-test.part";
constexpr size_t kMaxBytes = 1024 * 1024;
constexpr char kHashHeader[] = "X-Package-SHA256";
constexpr char kTokenHeader[] = "X-Bench-Key";
WebServer http(80);
File staging;
constexpr char kSsid[] = "OpenDGUS-Bench";
String key;
size_t bytes = 0;
bool fsReady = false, started = false, failed = false, finished = false;
unsigned long lastLog = 0;

String randomHex() {
  char hex[33];
  snprintf(hex, sizeof(hex), "%08lx%08lx%08lx%08lx", (unsigned long)esp_random(),
    (unsigned long)esp_random(), (unsigned long)esp_random(), (unsigned long)esp_random());
  return String(hex);
}
bool authorized() { return http.header(kTokenHeader) == key; }
void clearUpload() {
  if (staging) staging.close();
  if (fsReady) LittleFS.remove(kStaged);
  started = failed = finished = false;
  bytes = 0;
}
void ingest() {
  auto &u = http.upload();
  if (u.status == UPLOAD_FILE_START) {
    if (started || !authorized() || !fsReady) { failed = true; return; }
    started = true;
    staging = LittleFS.open(kStaged, "w");
    if (!staging) failed = true;
  } else if (u.status == UPLOAD_FILE_WRITE) {
    if (!started || failed) return;
    if (u.currentSize > kMaxBytes - bytes || staging.write(u.buf, u.currentSize) != u.currentSize) {
      failed = true;
      return;
    }
    bytes += u.currentSize;
  } else if (u.status == UPLOAD_FILE_END) {
    if (staging) staging.close();
    finished = started && !failed && u.totalSize == bytes;
  } else if (u.status == UPLOAD_FILE_ABORTED) {
    clearUpload();
  }
}
String storedHash() {
  File f = LittleFS.open(kStaged, "r");
  if (!f || f.size() != bytes) return "";
  mbedtls_sha256_context ctx;
  mbedtls_sha256_init(&ctx);
  int result = mbedtls_sha256_starts(&ctx, 0);
  uint8_t block[2048], digest[32];
  size_t remaining = bytes;
  while (!result && remaining) {
    size_t n = f.read(block, min(sizeof(block), remaining));
    if (!n) { result = -1; break; }
    remaining -= n;
    result = mbedtls_sha256_update(&ctx, block, n);
    delay(0);
  }
  if (!result) result = mbedtls_sha256_finish(&ctx, digest);
  mbedtls_sha256_free(&ctx);
  if (result) return "";
  char hex[65];
  for (size_t i = 0; i < sizeof(digest); ++i) snprintf(hex + i * 2, 3, "%02x", digest[i]);
  return String(hex);
}
void stage() {
  if (!authorized()) { clearUpload(); http.send(401, "application/json", "{\"error\":\"unauthorized\"}"); return; }
  String expected = http.header(kHashHeader);
  expected.toLowerCase();
  const bool validFormat = expected.length() == 64 &&
    expected.indexOf(' ') < 0 && expected.indexOf('\t') < 0;
  if (!fsReady) { clearUpload(); http.send(503, "application/json", "{\"error\":\"storage unavailable\"}"); return; }
  if (!finished || failed || !bytes || !validFormat) {
    clearUpload(); http.send(400, "application/json", "{\"error\":\"incomplete or invalid upload\"}"); return;
  }
  if (storedHash() != expected) {
    clearUpload(); http.send(422, "application/json", "{\"error\":\"SHA256 mismatch\"}"); return;
  }
  String reply = "{\"mode\":\"dry-run\",\"verified\":true,\"bytes\":" + String(bytes) +
    ",\"sha256\":\"" + expected + "\",\"display_written\":false}";
  clearUpload();
  http.send(200, "application/json", reply);
}
void printConnection() {
  Serial.printf("\nOpenDGUS Wi-Fi bench, NO DWIN writes.\nSSID: %s (open)\nBench key: %s\nIP: %s\nStorage: %s\n",
    kSsid, key.c_str(), WiFi.softAPIP().toString().c_str(), fsReady ? "ready" : "failed");
}
}  // namespace

void setup() {
  Serial.begin(115200);
  WiFi.mode(WIFI_AP);
  key = randomHex();
  if (!WiFi.softAP(kSsid, nullptr, 1, false, 1)) {
    Serial.println("Failed to start OpenDGUS test AP.");
    return;
  }
  // This bench uses the ESP board's data partition, not the display or its firmware.
  fsReady = LittleFS.begin(true);
  clearUpload();
  const char *headers[]{kHashHeader, kTokenHeader};
  http.collectHeaders(headers, 2);
  http.on("/health", HTTP_GET, []() {
    http.send(200, "application/json", "{\"mode\":\"dry-run\",\"max_bytes\":1048576,\"display_written\":false}");
  });
  http.on("/stage", HTTP_POST, stage, ingest);
  http.begin();
  printConnection();
}

void loop() {
  http.handleClient();
  if (WiFi.getMode() == WIFI_AP && millis() - lastLog > 4000) {
    lastLog = millis();
    printConnection();
  }
  delay(2);
}
