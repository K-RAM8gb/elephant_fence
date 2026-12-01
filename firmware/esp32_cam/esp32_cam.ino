#include <WiFi.h>
#include <HTTPClient.h>
#include "esp_camera.h"
#include "passwords.h"

// ---------- USER SETTINGS ----------
const char* WIFI_SSID  = WIFI_Name;
const char* WIFI_PASS  = WIFI_PASSWORD;
const char* SERVER_URL = API_ENDPOINT;  // e.g. "http://192.168.1.16:5000/frame"

// Set to false for normal PIR motion-triggered 5-second AI scan flow.
// Set to true only if you want to bypass PIR (pin 1) and stream continuously.
#define BYPASS_PIR_FOR_TESTING false

#define PIR_PIN    1
#define RELAY_PIN  2

// Most 1-channel relay modules turn ON when IN is LOW. If yours is the opposite, set to false.
#define RELAY_ACTIVE_LOW true

const unsigned long SCAN_DURATION_MS = 5000;   // Scan with AI for 5 seconds on motion
const unsigned long PIR_WARMUP_MS    = 30000;  // HC-SR501 warm-up delay on cold boot
const unsigned long FAILSAFE_OFF_MS  = 15000;  // Turn relay off if server unreachable while deterring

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

enum DeviceState {
  STATE_SLEEP,     // Low-power standby: camera idle, relay OFF, waiting for PIR (pin 1)
  STATE_SCANNING,  // Woken by PIR: streaming frames to AI for 5 seconds
  STATE_DETERRING  // Elephant confirmed: relay ON (pin 2) until AI clears cooldown
};

WiFiClient client;
HTTPClient http;

DeviceState deviceState = STATE_SLEEP;
unsigned long scanStartMs = 0;
unsigned long lastServerOkMs = 0;
bool relayState = false;
bool waitingForPirLow = false;

String buildServerEndpoint(const char* path) {
  String url(SERVER_URL);
  int idx = url.lastIndexOf('/');
  if (idx > 7) {  // after "http://"
    return url.substring(0, idx) + path;
  }
  return url + path;
}

bool parseBuzzerFromJson(const String& reply) {
  return (reply.indexOf("\"buzzer\":true") >= 0) || (reply.indexOf("\"buzzer\": true") >= 0);
}

void setRelay(bool on) {
  if (on == relayState) return;  // only switch when the state really changes
  relayState = on;
  bool level = RELAY_ACTIVE_LOW ? !on : on;
  digitalWrite(RELAY_PIN, level ? HIGH : LOW);
  Serial.println(on ? "[RELAY] GPIO 2 -> ON (Triggered!)" : "[RELAY] GPIO 2 -> OFF");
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
  config.jpeg_quality = 14;              // good quality with smaller file size & faster FPS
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
    String reply = http.getString();  // e.g. {"buzzer":true,"state":"LIVE"}
    buzzerOn = parseBuzzerFromJson(reply);
    ok = true;
  } else {
    Serial.printf("POST /frame failed, code: %d\n", code);
  }
  http.end();
  return ok;
}

// Notifies the AI server that the 5-second scan ended and checks final buzzer state.
void notifyServerSleep(bool &buzzerOn) {
  String sleepUrl = buildServerEndpoint("/sleep");
  http.begin(client, sleepUrl);
  http.setTimeout(2000);
  int code = http.POST("");
  if (code == 200) {
    String reply = http.getString();
    buzzerOn = parseBuzzerFromJson(reply);
  }
  http.end();
}

void enterSleepState(const char* reason) {
  setRelay(false);
  waitingForPirLow = (digitalRead(PIR_PIN) == HIGH);
  deviceState = STATE_SLEEP;
  WiFi.setSleep(true);  // Wi-Fi modem sleep while waiting for next PIR trigger
  Serial.println(reason);
}

void setup() {
  // Set the relay to OFF first so it does not glitch at boot
  pinMode(RELAY_PIN, OUTPUT);
  digitalWrite(RELAY_PIN, RELAY_ACTIVE_LOW ? HIGH : LOW);

  Serial.begin(115200);
  pinMode(PIR_PIN, INPUT);

  if (!initCamera()) {
    while (true) delay(1000);
  }
  connectWiFi();

  if (BYPASS_PIR_FOR_TESTING) {
    Serial.println(">>> TEST MODE: PIR bypassed. Continuous streaming enabled. <<<");
  } else {
    Serial.printf("PIR warming up (%lu s)...\n", PIR_WARMUP_MS / 1000);
    delay(PIR_WARMUP_MS);
    enterSleepState("Ready. Sleeping until PIR motion on GPIO 1...");
  }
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
    delay(10);
    return;
  }

  // --- PRODUCTION FLOW: PIR (Pin 1) -> Wake -> 5s AI Scan -> Relay (Pin 2) or Sleep ---
  unsigned long now = millis();

  switch (deviceState) {
    case STATE_SLEEP: {
      int pirVal = digitalRead(PIR_PIN);
      if (waitingForPirLow) {
        if (pirVal == LOW) {
          waitingForPirLow = false;
          Serial.println("[PIR] Reset LOW. Armed for next motion event.");
        }
        delay(50);
        return;
      }

      if (pirVal == HIGH) {
        WiFi.setSleep(false);  // Full Wi-Fi speed for 5s AI scan
        deviceState = STATE_SCANNING;
        scanStartMs = now;
        lastServerOkMs = now;
        Serial.println("[PIR] Motion detected on GPIO 1! Waking AI for 5-second scan...");
      } else {
        delay(50);
      }
      break;
    }

    case STATE_SCANNING: {
      camera_fb_t* fb = esp_camera_fb_get();
      bool buzzerOn = false;
      if (fb) {
        if (sendFrame(fb, buzzerOn)) {
          lastServerOkMs = now;
        }
        esp_camera_fb_return(fb);
      } else {
        Serial.println("Camera capture failed");
        delay(50);
      }

      if (buzzerOn) {
        setRelay(true);
        deviceState = STATE_DETERRING;
        Serial.println("[AI] ELEPHANT DETECTED! Relay active until threat clears.");
        return;
      }

      if ((now - scanStartMs) >= SCAN_DURATION_MS) {
        // 5-second scan window elapsed; verify final server decision before sleeping
        bool finalBuzzer = false;
        notifyServerSleep(finalBuzzer);
        if (finalBuzzer) {
          setRelay(true);
          deviceState = STATE_DETERRING;
          Serial.println("[AI] ELEPHANT DETECTED on final frame! Relay active.");
        } else {
          enterSleepState("[AI] 5s scan complete: no elephant detected. Going to sleep.");
        }
      } else {
        delay(10);
      }
      break;
    }

    case STATE_DETERRING: {
      camera_fb_t* fb = esp_camera_fb_get();
      bool buzzerOn = relayState;
      bool serverOk = false;

      if (fb) {
        serverOk = sendFrame(fb, buzzerOn);
        esp_camera_fb_return(fb);
      } else {
        delay(50);
      }

      if (serverOk) {
        lastServerOkMs = now;
        if (buzzerOn) {
          setRelay(true);
        } else {
          bool dummy = false;
          notifyServerSleep(dummy);
          enterSleepState("[AI] Elephant cleared (cooldown complete). Relay OFF, sleeping.");
        }
      } else if ((now - lastServerOkMs) >= FAILSAFE_OFF_MS) {
        enterSleepState("[WARN] Server unreachable during deterrence. Failsafe relay OFF & sleep.");
      }
      delay(10);
      break;
    }
  }
}
