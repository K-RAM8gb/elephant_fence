#include <WiFi.h>
#include <HTTPClient.h>
#include "esp_camera.h"

// ---------- USER SETTINGS ----------
const char* WIFI_SSID  = "Yohash";
const char* WIFI_PASS  = "12345678";
const char* SERVER_URL = "http://172.20.10.2:5000/frame";  // your computer's IP (updated to match 172.20.10.2)

// Set to true to bypass the PIR motion sensor and stream video continuously (server records consecutive 5-second clips).
// Set to false for standard motion-triggered 5-second video streaming upon PIR detection in field deployment.
#define BYPASS_PIR_FOR_TESTING true

#define PIR_PIN    1
#define RELAY_PIN  2

// Most 1-channel relay modules turn ON when IN is LOW. If yours is the opposite, set to false.
#define RELAY_ACTIVE_LOW true

const unsigned long STREAM_HOLD_MS = 5000;  // keep streaming for 5 seconds after motion detected

// ---------- CAMERA PINS (common ESP32-S3-CAM boards) ----------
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

unsigned long streamUntil = 0;
bool streaming = false;
bool relayState = false;

void setRelay(bool on) {
  if (on == relayState) return;   // only switch when the state really changes
  relayState = on;
  bool level = RELAY_ACTIVE_LOW ? !on : on;
  digitalWrite(RELAY_PIN, level ? HIGH : LOW);
  Serial.println(on ? "Relay ON (buzzer)" : "Relay OFF");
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
  config.jpeg_quality = 14;              // 14 provides great quality with smaller file size & faster frame rate
  config.fb_count = 2;
  config.fb_location = CAMERA_FB_IN_PSRAM;
  config.grab_mode = CAMERA_GRAB_LATEST;

  esp_err_t err = esp_camera_init(&config);
  if (err != ESP_OK) {
    Serial.printf("Camera init failed: 0x%x\n", err);
    return false;
  }
  return true;
}

void connectWiFi() {
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.print("Connecting to WiFi");
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.print("\nConnected, IP: ");
  Serial.println(WiFi.localIP());
}

// Sends one frame; returns true if the server replied OK. buzzerOn is set from the reply.
bool sendFrame(camera_fb_t* fb, bool &buzzerOn) {
  http.begin(client, SERVER_URL);
  http.setReuse(true);
  http.setTimeout(3000);
  http.addHeader("Content-Type", "image/jpeg");
  http.addHeader("Connection", "keep-alive");
  int code = http.POST(fb->buf, fb->len);
  bool ok = false;
  if (code == 200) {
    String reply = http.getString();          // e.g. {"buzzer":true}
    buzzerOn = (reply.indexOf("true") >= 0);
    ok = true;
  } else {
    Serial.printf("POST failed, code: %d\n", code);
  }
  http.end();
  return ok;
}

void setup() {
  // Set the relay to OFF first so it does not click at boot
  pinMode(RELAY_PIN, OUTPUT);
  digitalWrite(RELAY_PIN, RELAY_ACTIVE_LOW ? HIGH : LOW);

  Serial.begin(115200);
  pinMode(PIR_PIN, INPUT);

  if (!initCamera()) {
    while (true) delay(1000);
  }
  connectWiFi();

  if (BYPASS_PIR_FOR_TESTING) {
    Serial.println(">>> TEST MODE: PIR motion sensor bypassed. Continuous video streaming enabled. <<<");
  } else {
    Serial.println("PIR warming up (about 30 s)...");
    delay(30000);
  }
  Serial.println("Ready.");
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) {
    setRelay(false);
    connectWiFi();
  }

  // --- CONTINUOUS STREAMING TEST MODE (PIR BYPASSED) ---
  if (BYPASS_PIR_FOR_TESTING) {
    camera_fb_t* fb = esp_camera_fb_get();
    if (fb) {
      bool buzzerOn = false;
      if (sendFrame(fb, buzzerOn)) {
        setRelay(buzzerOn);
      }
      esp_camera_fb_return(fb);
    } else {
      Serial.println("Camera capture failed");
      delay(100);
    }
    delay(10); // Small delay to yield CPU to background WiFi stack
    return;
  }

  // --- STANDARD PIR MOTION-TRIGGERED STREAMING (5 SECONDS) ---
  unsigned long now = millis();

  // Motion seen: start or extend the streaming window (5 seconds)
  if (digitalRead(PIR_PIN) == HIGH) {
    if (!streaming) Serial.println("Motion detected! 5-second streaming window started...");
    streaming = true;
    streamUntil = now + STREAM_HOLD_MS;
  }

  if (streaming) {
    if (now > streamUntil) {
      streaming = false;
      setRelay(false);
      Serial.println("5-second streaming window completed. Returning to standby.");
    } else {
      camera_fb_t* fb = esp_camera_fb_get();
      if (fb) {
        bool buzzerOn = false;
        if (sendFrame(fb, buzzerOn)) {
          setRelay(buzzerOn);
        }
        esp_camera_fb_return(fb);
      }
    }
  } else {
    delay(50);
  }
}