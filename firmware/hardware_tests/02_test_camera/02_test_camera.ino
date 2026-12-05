/*
 * Hardware Test 02: OV3660 Camera + OPI PSRAM (Fence ESP32-S3)
 *
 * Uses the exact fence_node.ino pinout.
 * Arduino IDE settings: ESP32S3 Dev Module, PSRAM: "OPI PSRAM".
 */

#include "esp_camera.h"

// Built-in OV3660 pinout from fence_node.ino (internal camera ribbon)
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

unsigned long frameCount = 0;

void setup() {
  Serial.begin(115200);
  delay(500);
  Serial.println("\n=== [TEST 02] OV3660 Camera & PSRAM ===");

  if (!psramFound()) {
    Serial.println("[FAIL] PSRAM NOT detected! Enable Tools -> PSRAM -> OPI PSRAM.");
    while (true) delay(1000);
  }
  Serial.printf("[PASS] PSRAM detected: %u bytes total, %u bytes free\n",
                (unsigned)ESP.getPsramSize(), (unsigned)ESP.getFreePsram());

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
    Serial.printf("[FAIL] Camera init failed: 0x%x\n", err);
    while (true) delay(1000);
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

  Serial.println("[PASS] Camera initialized (VGA JPEG in PSRAM). Capturing 1 FPS...");
}

void loop() {
  unsigned long t0 = millis();
  camera_fb_t* fb = esp_camera_fb_get();
  unsigned long captureMs = millis() - t0;

  if (fb && fb->len > 0) {
    frameCount++;
    Serial.printf("[CAM #%lu] %ux%u JPEG | %u bytes | capture=%lu ms | free PSRAM=%u bytes\n",
                  frameCount,
                  (unsigned)fb->width,
                  (unsigned)fb->height,
                  (unsigned)fb->len,
                  captureMs,
                  (unsigned)ESP.getFreePsram());
    esp_camera_fb_return(fb);
  } else {
    Serial.println("[FAIL] Camera frame capture failed!");
    if (fb) esp_camera_fb_return(fb);
  }

  delay(1000);
}
