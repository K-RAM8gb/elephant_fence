#include <WiFi.h>
#include <HTTPClient.h>
#include <SPI.h>
#include <LoRa.h>
#include "esp_camera.h"
#include "passwords.h"

// ---------- USER SETTINGS ----------
const char* WIFI_SSID  = WIFI_Name;
const char* WIFI_PASS  = WIFI_PASSWORD;
const char* SERVER_URL = API_ENDPOINT;  // e.g. "http://192.168.1.16:5000/frame"

#define FENCE_NODE_ID    "FENCE01"
#define RELAY_PIN        2
// Most 1-channel relay modules turn ON when IN is LOW. If yours is inverted, set to false.
#define RELAY_ACTIVE_LOW true

const unsigned long LORA_HEARTBEAT_MS = 10000;  // Slow LoRa heartbeat while LIVE
const unsigned long FAILSAFE_OFF_MS   = 15000;  // Turn relay OFF if server unreachable for 15s

// ---------- 433 MHz LoRa SX1278 (Ra-02) SPI PINS ----------
// Conflict-free GPIOs on ESP32-S3-CAM N16R8:
// Avoids internal OV3660 camera pins (4-13, 15-18), onboard microSD pins (38-40),
// OPI PSRAM pins (33-37), native USB (19-20), relay pin (2), and strapping pins (0, 3, 45, 46).
#define LORA_SCK   14
#define LORA_MISO  21
#define LORA_MOSI  47
#define LORA_CS    41
#define LORA_RST   42
#define LORA_DIO0  1

// Match these RF parameters identically on village_node.ino
#define LORA_FREQ_HZ       433E6
#define LORA_SYNC_WORD     0xF3
#define LORA_SPREAD_FACTOR 7
#define LORA_BANDWIDTH_HZ  125E3
#define LORA_TX_POWER_DBM  10    // Safe for tabletop demo; raise to 17-20 for field deployment

// ---------- BUILT-IN OV3660 CAMERA PINS (ESP32-S3-CAM, internal ribbon) ----------
#define PWDN_GPIO_NUM  -1
#define RESET_GPIO_NUM -1
#define XCLK_GPIO_NUM  15
#define SIOD_GPIO_NUM  4
#define SIOC_GPIO_NUM  5
#define Y9_GPIO_NUM    16
#define Y8_GPIO_NUM    17
#define Y7_GPIO_NUM    18
#define Y6_GPIO_NUM    12
#define Y5_GPIO_NUM    10
#define Y4_GPIO_NUM    8
#define Y3_GPIO_NUM    9
#define Y2_GPIO_NUM    11
#define VSYNC_GPIO_NUM 6
#define HREF_GPIO_NUM  7
#define PCLK_GPIO_NUM  13

WiFiClient client;
HTTPClient http;

bool relayState = false;
bool loraReady = false;
int lastAlertSeq = 0;
unsigned long lastServerOkMs = 0;
unsigned long lastLoRaHeartbeatMs = 0;

void setRelay(bool on) {
  if (on == relayState) return;
  relayState = on;
  bool level = RELAY_ACTIVE_LOW ? !on : on;
  digitalWrite(RELAY_PIN, level ? HIGH : LOW);
  Serial.println(on ? "[RELAY] GPIO 2 -> ON (ENERGIZED)" : "[RELAY] GPIO 2 -> OFF (SAFE)");
}

bool parseFenceFromJson(const String& reply) {
  return (reply.indexOf("\"fence\":true") >= 0) || (reply.indexOf("\"fence\": true") >= 0);
}

int parseAlertSeqFromJson(const String& reply, int fallback) {
  int keyIdx = reply.indexOf("\"alert_seq\"");
  if (keyIdx < 0) return fallback;
  int colonIdx = reply.indexOf(':', keyIdx);
  if (colonIdx < 0) return fallback;

  int i = colonIdx + 1;
  while (i < (int)reply.length() && (reply[i] == ' ' || reply[i] == '\t')) {
    i++;
  }
  if (i >= (int)reply.length() || !isDigit(reply[i])) return fallback;

  int val = 0;
  while (i < (int)reply.length() && isDigit(reply[i])) {
    val = (val * 10) + (reply[i] - '0');
    i++;
  }
  return val;
}

void sendLoRaPacket(const String& payload) {
  if (!loraReady) return;
  LoRa.beginPacket();
  LoRa.print(payload);
  LoRa.endPacket();
  Serial.printf("[LORA TX] %s\n", payload.c_str());
}

bool initLoRa() {
  SPI.begin(LORA_SCK, LORA_MISO, LORA_MOSI, LORA_CS);
  LoRa.setPins(LORA_CS, LORA_RST, LORA_DIO0);

  if (!LoRa.begin(LORA_FREQ_HZ)) {
    Serial.println("[ERROR] SX1278 LoRa init failed! Check SPI pins, 3.3V power, and antenna.");
    return false;
  }

  LoRa.setSyncWord(LORA_SYNC_WORD);
  LoRa.setSpreadingFactor(LORA_SPREAD_FACTOR);
  LoRa.setSignalBandwidth(LORA_BANDWIDTH_HZ);
  LoRa.setTxPower(LORA_TX_POWER_DBM);

  Serial.println("[LORA] SX1278 initialized at 433 MHz (SF7, BW 125kHz, SyncWord 0xF3).");
  return true;
}

bool initCamera() {
  camera_config_t config;
  config.ledc_channel = LEDC_CHANNEL_0;
  config.ledc_timer   = LEDC_TIMER_0;
  config.pin_d0 = Y2_GPIO_NUM;
  config.pin_d1 = Y3_GPIO_NUM;
  config.pin_d2 = Y4_GPIO_NUM;
  config.pin_d3 = Y5_GPIO_NUM;
  config.pin_d4 = Y6_GPIO_NUM;
  config.pin_d5 = Y7_GPIO_NUM;
  config.pin_d6 = Y8_GPIO_NUM;
  config.pin_d7 = Y9_GPIO_NUM;
  config.pin_xclk = XCLK_GPIO_NUM;
  config.pin_pclk = PCLK_GPIO_NUM;
  config.pin_vsync = VSYNC_GPIO_NUM;
  config.pin_href = HREF_GPIO_NUM;
  config.pin_sccb_sda = SIOD_GPIO_NUM;
  config.pin_sccb_scl = SIOC_GPIO_NUM;
  config.pin_pwdn = PWDN_GPIO_NUM;
  config.pin_reset = RESET_GPIO_NUM;
  config.xclk_freq_hz = 20000000;
  config.pixel_format = PIXFORMAT_JPEG;
  config.frame_size = FRAMESIZE_VGA;     // 640x480
  config.jpeg_quality = 14;
  config.fb_count = 2;
  config.fb_location = CAMERA_FB_IN_PSRAM;
  config.grab_mode = CAMERA_GRAB_LATEST;

  esp_err_t err = esp_camera_init(&config);
  if (err != ESP_OK) {
    Serial.printf("[ERROR] Camera init failed: 0x%x\n", err);
    return false;
  }

  sensor_t *s = esp_camera_sensor_get();
  if (s != nullptr) {
    Serial.printf("[CAM] Detected sensor PID: 0x%04X\n", (unsigned)s->id.PID);
    if (s->id.PID == OV3660_PID) {
      s->set_vflip(s, 1);
      s->set_brightness(s, 1);
      s->set_saturation(s, -1);
      Serial.println("[CAM] OV3660 auto-calibration applied (vflip=1, brightness=1, saturation=-1).");
    }
  }

  Serial.println("[CAM] OV3660 VGA JPEG camera ready.");
  return true;
}

void connectWiFi() {
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);  // Full Wi-Fi responsiveness for always-on streaming
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.print("Connecting to WiFi");
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.printf("\n[WIFI] Connected! IP: %s | RSSI: %d dBm\n",
                WiFi.localIP().toString().c_str(), WiFi.RSSI());
}

// Sends one JPEG frame over HTTP/1.1 keep-alive; parses "fence" and "alert_seq".
bool sendFrame(camera_fb_t* fb, bool& fenceOn, int& alertSeq) {
  http.setReuse(true);  // Must be called BEFORE http.begin() to keep TCP socket alive
  if (!http.begin(client, SERVER_URL)) {
    Serial.println("[HTTP] http.begin() failed");
    return false;
  }
  http.setTimeout(3000);
  http.addHeader("Content-Type", "image/jpeg");
  http.addHeader("Connection", "keep-alive");

  int code = http.POST(fb->buf, fb->len);
  bool ok = false;
  if (code == 200) {
    String reply = http.getString();  // {"fence":true|false,"state":"...","alert_seq":N}
    fenceOn = parseFenceFromJson(reply);
    alertSeq = parseAlertSeqFromJson(reply, alertSeq);
    ok = true;
  } else {
    Serial.printf("[HTTP] POST /frame failed, code: %d\n", code);
  }
  http.end();
  return ok;
}

void setup() {
  // Initialize relay OFF first so GPIO 2 never glitches at boot
  pinMode(RELAY_PIN, OUTPUT);
  digitalWrite(RELAY_PIN, RELAY_ACTIVE_LOW ? HIGH : LOW);

  Serial.begin(115200);
  delay(500);
  Serial.println("\n=== FENCE NODE (Always-On Vision + 433 MHz LoRa TX) ===");

  if (!initCamera()) {
    while (true) delay(1000);
  }

  loraReady = initLoRa();
  connectWiFi();
  lastServerOkMs = millis();
  Serial.println("[READY] Always-on streaming started.");
}

void loop() {
  unsigned long now = millis();

  // Wi-Fi drop fail-safe
  if (WiFi.status() != WL_CONNECTED) {
    if (relayState) {
      setRelay(false);
      sendLoRaPacket(String("CLEAR|") + FENCE_NODE_ID + "|WATCHDOG");
      Serial.println("[WATCHDOG] Wi-Fi lost while relay ON -> Relay OFF + LoRa CLEAR");
    }
    http.end();
    connectWiFi();
    lastServerOkMs = millis();
    return;
  }

  camera_fb_t* fb = esp_camera_fb_get();
  if (!fb) {
    Serial.println("[CAM] Frame capture failed");
    delay(50);
    return;
  }

  bool fenceOn = relayState;
  int serverSeq = lastAlertSeq;
  bool serverOk = sendFrame(fb, fenceOn, serverSeq);
  esp_camera_fb_return(fb);

  now = millis();
  if (serverOk) {
    lastServerOkMs = now;
    bool prevRelay = relayState;
    setRelay(fenceOn);
    lastAlertSeq = serverSeq;

    if (fenceOn && !prevRelay) {
      // Edge-triggered ON: repeat 2x spaced 150 ms for reliable village delivery
      String msg = String("ALERT|") + FENCE_NODE_ID + "|" + String(serverSeq);
      sendLoRaPacket(msg);
      delay(150);
      sendLoRaPacket(msg);
      lastLoRaHeartbeatMs = millis();
    } else if (!fenceOn && prevRelay) {
      // Edge-triggered OFF
      String msg = String("CLEAR|") + FENCE_NODE_ID + "|" + String(serverSeq);
      sendLoRaPacket(msg);
    } else if (fenceOn && (now - lastLoRaHeartbeatMs) >= LORA_HEARTBEAT_MS) {
      // Slow heartbeat while LIVE
      String msg = String("ALERT|") + FENCE_NODE_ID + "|" + String(serverSeq);
      sendLoRaPacket(msg);
      lastLoRaHeartbeatMs = now;
    }
  } else {
    // 15-second hardware fail-safe watchdog
    if (relayState && (now - lastServerOkMs) >= FAILSAFE_OFF_MS) {
      setRelay(false);
      sendLoRaPacket(String("CLEAR|") + FENCE_NODE_ID + "|WATCHDOG");
      Serial.println("[WATCHDOG] No HTTP 200 for 15s -> Relay OFF + LoRa CLEAR");
    }
    delay(100);
  }

  delay(10);
}
