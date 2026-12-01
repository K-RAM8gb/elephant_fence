/*
 * ESP32-S3 Elephant Fence - Hardware Checkpoint Tester
 *
 * Upload this sketch, open Serial Monitor at 115200 baud (Newline or Both NL & CR),
 * and enter a checkpoint number (1-5) to test each item individually:
 *   1 -> Relay Module test (GPIO 2)
 *   2 -> PIR Motion Sensor test (GPIO 1)
 *   3 -> Camera Module + PSRAM test
 *   4 -> Wi-Fi + Python Edge Server (/health & /frame) test
 *   5 -> Mini End-to-End Flow test (PIR -> 5s Scan -> Server -> Relay)
 */

#include <WiFi.h>
#include <HTTPClient.h>
#include "esp_camera.h"

#if __has_include("passwords.h")
  #include "passwords.h"
#elif __has_include("../../esp32_cam/passwords.h")
  #include "../../esp32_cam/passwords.h"
#else
  // If Arduino IDE cannot see esp32_cam/passwords.h, copy passwords.h into this folder
  // or fill in your credentials below before running Checkpoint 4 or 5.
  #define WIFI_Name     "YOUR_WIFI_SSID"
  #define WIFI_PASSWORD "YOUR_WIFI_PASSWORD"
  #define API_ENDPOINT  "http://192.168.1.16:5000/frame"
#endif

#define PIR_PIN          1
#define RELAY_PIN        2
#define RELAY_ACTIVE_LOW true

// Camera pins (ESP32-S3-CAM)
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

bool cameraReady = false;

void setRelayRaw(bool on) {
  bool level = RELAY_ACTIVE_LOW ? !on : on;
  digitalWrite(RELAY_PIN, level ? HIGH : LOW);
}

String buildEndpoint(const char* path) {
  String url(API_ENDPOINT);
  int idx = url.lastIndexOf('/');
  if (idx > 7) {
    return url.substring(0, idx) + path;
  }
  return url + path;
}

bool parseBuzzer(const String& reply) {
  return (reply.indexOf("\"buzzer\":true") >= 0) || (reply.indexOf("\"buzzer\": true") >= 0);
}

void printMenu() {
  Serial.println("\n==================================================");
  Serial.println("  ESP32-S3 HARDWARE CHECKPOINT TESTER");
  Serial.println("==================================================");
  Serial.println("  [1] Test Relay Module      (GPIO 2)");
  Serial.println("  [2] Test PIR Motion Sensor (GPIO 1, 20s live)");
  Serial.println("  [3] Test Camera & PSRAM    (5 test frames)");
  Serial.println("  [4] Test Wi-Fi & Server    (/health + /frame)");
  Serial.println("  [5] Test Full 5s Flow      (PIR -> Scan -> Relay)");
  Serial.println("==================================================");
  Serial.println("Type 1, 2, 3, 4, or 5 and press Enter:");
}

// ---------- CHECKPOINT 1: RELAY ----------
void runCheckpoint1Relay() {
  Serial.println("\n--- [CHECKPOINT 1] Relay Module (GPIO 2) ---");
  Serial.printf("RELAY_ACTIVE_LOW = %s\n", RELAY_ACTIVE_LOW ? "true (ON=LOW, OFF=HIGH)" : "false (ON=HIGH, OFF=LOW)");
  Serial.println("Listen for clicks and watch the relay LED for 3 cycles:");

  for (int i = 1; i <= 3; i++) {
    Serial.printf("  Cycle %d/3 -> Relay ON  (GPIO 2 = %s)\n", i, RELAY_ACTIVE_LOW ? "LOW" : "HIGH");
    setRelayRaw(true);
    delay(2000);

    Serial.printf("  Cycle %d/3 -> Relay OFF (GPIO 2 = %s)\n", i, RELAY_ACTIVE_LOW ? "HIGH" : "LOW");
    setRelayRaw(false);
    delay(2000);
  }
  Serial.println("[DONE] Checkpoint 1 complete. If relay stayed ON when it said OFF, set RELAY_ACTIVE_LOW to false.");
}

// ---------- CHECKPOINT 2: PIR MOTION SENSOR ----------
void runCheckpoint2Pir() {
  Serial.println("\n--- [CHECKPOINT 2] PIR Motion Sensor (GPIO 1) ---");
  Serial.println("Wave your hand in front of the PIR sensor. Monitoring for 20 seconds...");
  Serial.println("(Note: HC-SR501 needs ~30s after power-on before readings stabilize.)");

  int prev = digitalRead(PIR_PIN);
  int triggers = 0;
  bool sawHigh = (prev == HIGH);
  bool sawLow = (prev == LOW);

  Serial.printf("Initial GPIO 1 state: %s\n", prev == HIGH ? "HIGH (Motion)" : "LOW (Idle)");
  unsigned long start = millis();

  while (millis() - start < 20000) {
    int cur = digitalRead(PIR_PIN);
    if (cur != prev) {
      unsigned long elapsed = (millis() - start) / 1000;
      if (cur == HIGH) {
        triggers++;
        sawHigh = true;
        Serial.printf("  [%2lus] GPIO 1: LOW -> HIGH  [MOTION DETECTED #%d]\n", elapsed, triggers);
      } else {
        sawLow = true;
        Serial.printf("  [%2lus] GPIO 1: HIGH -> LOW  [CLEAR]\n", elapsed);
      }
      prev = cur;
    }
    delay(30);
  }

  if (sawHigh && sawLow) {
    Serial.printf("[PASS] Checkpoint 2: PIR toggled cleanly (%d motion trigger(s) observed).\n", triggers);
  } else if (sawHigh && !sawLow) {
    Serial.println("[WARN] Checkpoint 2: GPIO 1 stayed HIGH the whole 20s (still warming up, sensitivity/time pot max, or wiring check).");
  } else {
    Serial.println("[WARN] Checkpoint 2: GPIO 1 stayed LOW the whole 20s (no motion seen, or check VCC/GND/OUT->GPIO 1).");
  }
}

// ---------- CHECKPOINT 3: CAMERA ----------
bool ensureCameraInit() {
  if (cameraReady) return true;

  Serial.printf("PSRAM detected: %s\n", psramFound() ? "YES" : "NO (Check Tools -> PSRAM -> OPI PSRAM!)");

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
  config.frame_size = FRAMESIZE_VGA;
  config.jpeg_quality = 14;
  config.fb_count = 2;
  config.fb_location = psramFound() ? CAMERA_FB_IN_PSRAM : CAMERA_FB_IN_DRAM;
  config.grab_mode = CAMERA_GRAB_LATEST;

  esp_err_t err = esp_camera_init(&config);
  if (err != ESP_OK) {
    Serial.printf("[FAIL] Camera init failed with error 0x%x\n", err);
    return false;
  }
  cameraReady = true;
  return true;
}

void runCheckpoint3Camera() {
  Serial.println("\n--- [CHECKPOINT 3] Camera Module & PSRAM ---");
  if (!ensureCameraInit()) return;

  int okFrames = 0;
  for (int i = 1; i <= 5; i++) {
    unsigned long t0 = millis();
    camera_fb_t* fb = esp_camera_fb_get();
    unsigned long dt = millis() - t0;
    if (fb && fb->len > 0) {
      okFrames++;
      Serial.printf("  Frame %d/5: %dx%d JPEG, %u bytes (%lu ms)\n",
                    i, fb->width, fb->height, (unsigned)fb->len, dt);
      esp_camera_fb_return(fb);
    } else {
      Serial.printf("  Frame %d/5: FAILED to capture\n", i);
      if (fb) esp_camera_fb_return(fb);
    }
    delay(150);
  }

  if (okFrames == 5) {
    Serial.println("[PASS] Checkpoint 3: Camera initialized and captured 5/5 valid JPEG frames.");
  } else {
    Serial.printf("[FAIL] Checkpoint 3: Captured %d/5 frames.\n", okFrames);
  }
}

// ---------- CHECKPOINT 4: WIFI & SERVER ----------
bool ensureWiFi() {
  if (WiFi.status() == WL_CONNECTED) return true;
  Serial.printf("Connecting to Wi-Fi SSID '%s'", WIFI_Name);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_Name, WIFI_PASSWORD);

  unsigned long start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 15000) {
    delay(500);
    Serial.print(".");
  }
  Serial.println();

  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("[FAIL] Wi-Fi connection timed out. Check SSID/password & 2.4GHz network.");
    return false;
  }
  Serial.printf("Wi-Fi connected! ESP32 IP: %s | RSSI: %d dBm\n",
                WiFi.localIP().toString().c_str(), WiFi.RSSI());
  return true;
}

void runCheckpoint4WifiServer() {
  Serial.println("\n--- [CHECKPOINT 4] Wi-Fi & Python Edge Server ---");
  if (!ensureWiFi()) return;

  WiFiClient client;
  HTTPClient http;

  String healthUrl = buildEndpoint("/health");
  Serial.printf("Checking GET %s ...\n", healthUrl.c_str());
  http.begin(client, healthUrl);
  http.setTimeout(3000);
  int code = http.GET();
  if (code == 200) {
    Serial.printf("[PASS] /health replied 200: %s\n", http.getString().c_str());
  } else {
    Serial.printf("[FAIL] /health returned HTTP %d. Ensure run_server.py is running & firewall allows port 5000.\n", code);
    http.end();
    return;
  }
  http.end();

  if (ensureCameraInit()) {
    camera_fb_t* fb = esp_camera_fb_get();
    if (fb) {
      Serial.printf("Sending 1 test JPEG frame (%u bytes) to %s ...\n", (unsigned)fb->len, API_ENDPOINT);
      http.begin(client, API_ENDPOINT);
      http.setTimeout(3000);
      http.addHeader("Content-Type", "image/jpeg");
      int pCode = http.POST(fb->buf, fb->len);
      if (pCode == 200) {
        Serial.printf("[PASS] /frame replied 200: %s\n", http.getString().c_str());
      } else {
        Serial.printf("[FAIL] /frame returned HTTP %d\n", pCode);
      }
      http.end();
      esp_camera_fb_return(fb);
    }
  } else {
    Serial.println("[SKIP] Skipping /frame JPEG upload because camera init failed.");
  }
}

// ---------- CHECKPOINT 5: MINI FULL FLOW ----------
void runCheckpoint5FullFlow() {
  Serial.println("\n--- [CHECKPOINT 5] Full Flow (PIR -> 5s AI Scan -> Relay or Sleep) ---");
  if (!ensureCameraInit() || !ensureWiFi()) {
    Serial.println("[FAIL] Prerequisites (Camera + Wi-Fi) not ready.");
    return;
  }

  Serial.println("Waiting up to 30 seconds for PIR motion on GPIO 1...");
  unsigned long waitStart = millis();
  bool triggered = false;
  while (millis() - waitStart < 30000) {
    if (digitalRead(PIR_PIN) == HIGH) {
      triggered = true;
      break;
    }
    delay(50);
  }

  if (!triggered) {
    Serial.println("[TIMEOUT] No PIR motion detected in 30s. Trigger the sensor and retry.");
    return;
  }

  Serial.println("[WAKE] PIR triggered! Scanning with AI for 5 seconds...");
  WiFiClient client;
  HTTPClient http;
  unsigned long scanStart = millis();
  bool elephantSeen = false;
  int framesSent = 0;

  while (millis() - scanStart < 5000) {
    camera_fb_t* fb = esp_camera_fb_get();
    if (fb) {
      http.begin(client, API_ENDPOINT);
      http.setTimeout(3000);
      http.addHeader("Content-Type", "image/jpeg");
      int code = http.POST(fb->buf, fb->len);
      if (code == 200) {
        framesSent++;
        if (parseBuzzer(http.getString())) {
          elephantSeen = true;
          setRelayRaw(true);
          Serial.println("[TRIGGER] Elephant detected by AI -> Relay ON (GPIO 2)!");
        }
      }
      http.end();
      esp_camera_fb_return(fb);
    }
    if (elephantSeen) break;
    delay(20);
  }

  if (!elephantSeen) {
    http.begin(client, buildEndpoint("/sleep"));
    http.setTimeout(2000);
    int sCode = http.POST("");
    if (sCode == 200 && parseBuzzer(http.getString())) {
      elephantSeen = true;
    }
    http.end();
  }

  if (elephantSeen) {
    setRelayRaw(true);
    Serial.printf("[PASS] Sent %d frames -> Elephant confirmed -> Relay ON for 3s test...\n", framesSent);
    delay(3000);
    setRelayRaw(false);
    Serial.println("[DONE] Relay turned OFF after test.");
  } else {
    setRelayRaw(false);
    Serial.printf("[PASS] Sent %d frames in 5s -> No elephant -> Relay OFF -> Sleep state.\n", framesSent);
  }
}

void setup() {
  pinMode(RELAY_PIN, OUTPUT);
  setRelayRaw(false);
  pinMode(PIR_PIN, INPUT);

  Serial.begin(115200);
  delay(1000);
  printMenu();
}

void loop() {
  if (Serial.available()) {
    char cmd = Serial.read();
    if (cmd == '\n' || cmd == '\r' || cmd == ' ') return;

    switch (cmd) {
      case '1': runCheckpoint1Relay(); break;
      case '2': runCheckpoint2Pir(); break;
      case '3': runCheckpoint3Camera(); break;
      case '4': runCheckpoint4WifiServer(); break;
      case '5': runCheckpoint5FullFlow(); break;
      default:
        Serial.printf("Unknown command '%c'. Enter 1-5.\n", cmd);
        break;
    }
    printMenu();
  }
  delay(20);
}
