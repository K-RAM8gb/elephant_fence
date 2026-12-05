#include <WiFi.h>
#include <WiFiUdp.h>
#include <HTTPClient.h>
#include "esp_camera.h"
#include "passwords.h"

// ---------- USER SETTINGS ----------
const char* WIFI_SSID  = WIFI_Name;
const char* WIFI_PASS  = WIFI_PASSWORD;
const char* SERVER_URL = API_ENDPOINT;  // e.g. "http://192.168.1.16:5000/frame"

// Direct Fence-to-Village Wi-Fi UDP target (override in passwords.h if needed)
#ifndef VILLAGE_IP
#define VILLAGE_IP "255.255.255.255"  // Local Wi-Fi broadcast, or Village ESP32's IP
#endif
#ifndef VILLAGE_PORT
#define VILLAGE_PORT 4210
#endif

const char*    VILLAGE_HOST     = VILLAGE_IP;
const uint16_t VILLAGE_UDP_PORT = VILLAGE_PORT;

#define FENCE_NODE_ID    "FENCE01"
#define RELAY_PIN        2
// Most 1-channel relay modules turn ON when IN is LOW. If yours is inverted, set to false.
#define RELAY_ACTIVE_LOW true

// ---------- FENCE HEALTH SENSORS (extra signals to Village ESP32) ----------
// Fence-broken: wire a continuity loop along the fence between GPIO 14 and GND.
//   Intact = loop closed to GND (LOW). Broken wire = pulled HIGH by INPUT_PULLUP.
#define FENCE_LOOP_PIN     14
// Fence voltage: feed a divider (fence supply -> 0..3.3 V) into GPIO 1 (ADC1_CH0).
#define VOLTAGE_ADC_PIN    1
const int VOLTAGE_DROP_ADC = 2200;  // ADC (0-4095) below this  -> VOLTAGE_DROP   (calibrate!)
const int VOLTAGE_ZERO_ADC = 200;   // ADC below this           -> VOLTAGE_ZERO   (calibrate!)
const unsigned long HEALTH_CHECK_MS     = 200;
const unsigned long HEALTH_HEARTBEAT_MS = 10000;  // Village watchdog is 60 s

const unsigned long ALERT_HEARTBEAT_MS = 10000;  // Slow Wi-Fi alert heartbeat while LIVE
const unsigned long FAILSAFE_OFF_MS    = 15000;  // Turn relay OFF if server unreachable for 15s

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
WiFiUDP villageUdp;

bool relayState = false;
bool pendingWatchdogClear = false;
int lastAlertSeq = 0;
unsigned long lastServerOkMs = 0;
unsigned long lastAlertHeartbeatMs = 0;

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

void sendVillageAlert(const String& payload) {
  if (WiFi.status() != WL_CONNECTED) return;

  IPAddress targetIp;
  bool started = targetIp.fromString(VILLAGE_HOST)
                     ? villageUdp.beginPacket(targetIp, VILLAGE_UDP_PORT)
                     : villageUdp.beginPacket(VILLAGE_HOST, VILLAGE_UDP_PORT);
  if (!started) {
    Serial.printf("[WIFI ALERT] udp.beginPacket() failed for %s:%u\n",
                  VILLAGE_HOST, VILLAGE_UDP_PORT);
    return;
  }
  villageUdp.print(payload);
  if (villageUdp.endPacket() == 1) {
    Serial.printf("[WIFI ALERT TX -> %s:%u] %s\n",
                  VILLAGE_HOST, VILLAGE_UDP_PORT, payload.c_str());
  } else {
    Serial.printf("[WIFI ALERT] udp.endPacket() failed for %s:%u\n",
                  VILLAGE_HOST, VILLAGE_UDP_PORT);
  }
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
  config.fb_count = 1;
  config.fb_location = CAMERA_FB_IN_PSRAM;
  config.grab_mode = CAMERA_GRAB_WHEN_EMPTY;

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
  villageUdp.begin(0);
}

// Sends one JPEG frame over HTTP/1.1 keep-alive; parses "fence" and "alert_seq".
bool sendFrame(camera_fb_t* fb, bool& fenceOn, int& alertSeq) {
  http.setReuse(true);  // Must be called BEFORE http.begin() to keep TCP socket alive
  if (!http.begin(client, SERVER_URL)) {
    Serial.println("[HTTP] http.begin() failed");
    return false;
  }
  http.setTimeout(5000);
  http.addHeader("Content-Type", "image/jpeg");
  http.addHeader("Connection", "keep-alive");

  static int traceCount = 0;
  bool trace = (traceCount < 3);
  if (trace) Serial.printf("[TRACE] Posting %u bytes to %s\n", (unsigned)fb->len, SERVER_URL);

  int code = http.POST(fb->buf, fb->len);
  if (trace) {
    Serial.printf("[TRACE] http.POST() returned %d\n", code);
    traceCount++;
  }
  bool ok = false;
  if (code == 200) {
    static bool firstFrameLogged = false;
    if (!firstFrameLogged) {
      Serial.println("[HTTP] First frame sent (HTTP 200)!");
      firstFrameLogged = true;
    }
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

void diagGrabFrame(const char* stage) {
  Serial.printf("[DIAG] %s: calling esp_camera_fb_get()...\n", stage);
  camera_fb_t* fb = esp_camera_fb_get();
  if (fb) {
    Serial.printf("[DIAG] %s: OK (%u bytes)\n", stage, (unsigned)fb->len);
    esp_camera_fb_return(fb);
  } else {
    Serial.printf("[DIAG] %s: FAILED (null fb)\n", stage);
  }
}

void setup() {
  // Initialize relay OFF first so GPIO 2 never glitches at boot
  pinMode(RELAY_PIN, OUTPUT);
  digitalWrite(RELAY_PIN, RELAY_ACTIVE_LOW ? HIGH : LOW);

  pinMode(FENCE_LOOP_PIN, INPUT_PULLUP);
  pinMode(VOLTAGE_ADC_PIN, INPUT);
  analogReadResolution(12);

  Serial.begin(115200);
  delay(500);
  Serial.println("\n=== FENCE NODE (Always-On Vision + Wi-Fi Alert TX) ===");

  if (!psramFound()) {
    Serial.println("[ERROR] PSRAM NOT detected! Check Tools -> PSRAM (OPI PSRAM / QSPI PSRAM).");
  } else {
    Serial.printf("[MEM] PSRAM: %u/%u bytes free | Heap: %u bytes free\n",
                  (unsigned)ESP.getFreePsram(), (unsigned)ESP.getPsramSize(),
                  (unsigned)ESP.getFreeHeap());
  }

  if (!initCamera()) {
    while (true) delay(1000);
  }
  diagGrabFrame("1. Pre-WiFi");

  connectWiFi();
  diagGrabFrame("2. Post-WiFi");

  lastServerOkMs = millis();
  Serial.println("[READY] Always-on streaming started.");
}

// ---------- Fence health monitor: sends FENCE_BROKEN / VOLTAGE_DROP / VOLTAGE_ZERO ----------
// Edge-triggered (sent 2x) + 10 s heartbeat while active; matching *_OK on recovery.
struct HealthSignal {
  const char* activeCmd;
  const char* clearCmd;
  bool active;
  unsigned long lastTx;
};
HealthSignal hFence = {"FENCE_BROKEN", "FENCE_OK",         false, 0};
HealthSignal hDrop  = {"VOLTAGE_DROP", "VOLTAGE_OK",       false, 0};
HealthSignal hZero  = {"VOLTAGE_ZERO", "VOLTAGE_RESTORED", false, 0};
unsigned long lastHealthCheckMs = 0;

void updateHealthSignal(HealthSignal& h, bool nowActive, unsigned long now) {
  String tail = String("|") + FENCE_NODE_ID + "|" + String(millis() / 1000);
  if (nowActive && !h.active) {
    h.active = true;
    sendVillageAlert(String(h.activeCmd) + tail);
    delay(150);
    sendVillageAlert(String(h.activeCmd) + tail);
    h.lastTx = now;
  } else if (!nowActive && h.active) {
    h.active = false;
    sendVillageAlert(String(h.clearCmd) + tail);
  } else if (nowActive && (now - h.lastTx) >= HEALTH_HEARTBEAT_MS) {
    sendVillageAlert(String(h.activeCmd) + tail);
    h.lastTx = now;
  }
}

void checkFenceHealth(unsigned long now) {
  if (now - lastHealthCheckMs < HEALTH_CHECK_MS) return;
  lastHealthCheckMs = now;

  bool broken = digitalRead(FENCE_LOOP_PIN) == HIGH;

  // Average a few ADC samples; hysteresis avoids flapping around thresholds.
  long sum = 0;
  for (int i = 0; i < 8; i++) sum += analogRead(VOLTAGE_ADC_PIN);
  int adc = sum / 8;
  bool zero = hZero.active ? (adc < VOLTAGE_ZERO_ADC + 50) : (adc < VOLTAGE_ZERO_ADC);
  bool drop = !zero && (hDrop.active ? (adc < VOLTAGE_DROP_ADC + 100) : (adc < VOLTAGE_DROP_ADC));

  updateHealthSignal(hFence, broken, now);
  updateHealthSignal(hDrop,  drop,   now);
  updateHealthSignal(hZero,  zero,   now);
}

void loop() {
  unsigned long now = millis();

  // Wi-Fi drop fail-safe
  if (WiFi.status() != WL_CONNECTED) {
    if (relayState) {
      setRelay(false);
      pendingWatchdogClear = true;
      Serial.println("[WATCHDOG] Wi-Fi lost while relay ON -> Relay OFF");
    }
    http.end();
    connectWiFi();
    if (pendingWatchdogClear) {
      sendVillageAlert(String("CLEAR|") + FENCE_NODE_ID + "|WATCHDOG");
      pendingWatchdogClear = false;
    }
    lastServerOkMs = millis();
    return;
  }

  checkFenceHealth(now);

  static int loopTrace = 0;
  if (loopTrace < 3) Serial.println("[TRACE] Calling esp_camera_fb_get()...");
  camera_fb_t* fb = esp_camera_fb_get();
  if (!fb) {
    Serial.println("[CAM] Frame capture failed");
    delay(50);
    return;
  }
  if (loopTrace < 3) {
    Serial.printf("[TRACE] Got frame: %u bytes\n", (unsigned)fb->len);
    loopTrace++;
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
      // Edge-triggered ON: repeat 2x spaced 150 ms for reliable village UDP delivery
      String msg = String("ALERT|") + FENCE_NODE_ID + "|" + String(serverSeq);
      sendVillageAlert(msg);
      delay(150);
      sendVillageAlert(msg);
      lastAlertHeartbeatMs = millis();
    } else if (!fenceOn && prevRelay) {
      // Edge-triggered OFF
      String msg = String("CLEAR|") + FENCE_NODE_ID + "|" + String(serverSeq);
      sendVillageAlert(msg);
    } else if (fenceOn && (now - lastAlertHeartbeatMs) >= ALERT_HEARTBEAT_MS) {
      // Slow heartbeat while LIVE
      String msg = String("ALERT|") + FENCE_NODE_ID + "|" + String(serverSeq);
      sendVillageAlert(msg);
      lastAlertHeartbeatMs = now;
    }
  } else {
    // 15-second hardware fail-safe watchdog
    if (relayState && (now - lastServerOkMs) >= FAILSAFE_OFF_MS) {
      setRelay(false);
      sendVillageAlert(String("CLEAR|") + FENCE_NODE_ID + "|WATCHDOG");
      Serial.println("[WATCHDOG] No HTTP 200 for 15s -> Relay OFF + Wi-Fi CLEAR");
    }
    delay(100);
  }

  delay(10);
}
