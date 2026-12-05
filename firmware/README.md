# Microcontroller Firmware & Hardware Wiring (`firmware/`)

Embedded Arduino firmware for the two-node **Smart Elephant Fence** hardware architecture and its standalone component verification suite.

---

## Job of This Folder

| Subfolder / File | Board | Role |
|---|---|---|
| [`fence_node/fence_node.ino`](fence_node/fence_node.ino) | **ESP32-S3-CAM (N16R8)** | Continuously captures VGA JPEG frames (`OV3660`) and posts them over HTTP/1.1 keep-alive to `server/server.py`. Drives the local **5V Relay (`GPIO 2`)**, sends edge-triggered **Wi-Fi UDP** alerts (`ALERT|FENCE01|<seq>` / `CLEAR|FENCE01|<seq>` + 10 s heartbeat while `LIVE`) directly to the Village ESP32 on port `4210`, and enforces a **15 s fail-safe watchdog** (`CLEAR|FENCE01|WATCHDOG`) if Wi-Fi drops or HTTP 200 replies stop. |
| [`fence_node/passwords.h.example`](fence_node/passwords.h.example) | — | Template defining `WIFI_Name`, `WIFI_PASSWORD`, `API_ENDPOINT`, `VILLAGE_IP`, and `VILLAGE_PORT`. Copy to `passwords.h` (gitignored) before flashing `fence_node.ino`. |
| [`village_node/village_node.ino`](village_node/village_node.ino) | **Standard ESP32** | Reference Wi-Fi UDP receiver (for teammate development) listening on port `4210` for `ALERT` / `CLEAR` packets. Activates Warning LED (`GPIO 25`), pulses active buzzer in a non-blocking 300 ms pattern (`GPIO 27`), supports local buzzer mute (`GPIO 32`), and auto-clears after 60 s (`AUTO_CLEAR_TIMEOUT_MS = 60000`) if link/heartbeat is lost. |
| [`hardware_tests/`](hardware_tests/) | Fence ESP32-S3 | Two isolated test sketches (`01_test_relay` and `02_test_camera`) to verify relay and camera hardware before integrating. |

---

## Electrical Safety & Wi-Fi Alert Protocol

> **Hardware Power Note:**
> - **5V Relay & Deterrent Load Power:** Power the 5V relay coil and mini-fence LED strip from a stable **5V** rail that shares a common **`GND`** with the ESP32-S3-CAM.

### Direct Fence-to-Village Wi-Fi UDP Protocol (For Teammate Integration)
- **Transport:** UDP over the shared 2.4 GHz Wi-Fi network (`VILLAGE_IP` defaults to `"255.255.255.255"` broadcast, or set directly to the Village ESP32's IP in `passwords.h`; `VILLAGE_PORT = 4210`).
- **Payloads sent by `fence_node.ino`:**
  - `ALERT|FENCE01|<seq>` — sent twice (150 ms apart) when `fence` turns ON, plus every `10000` ms while `LIVE`/`COOLDOWN`.
  - `CLEAR|FENCE01|<seq>` — sent when `fence` returns to OFF.
  - `CLEAR|FENCE01|WATCHDOG` — sent if the server becomes unreachable for 15 s (or upon Wi-Fi reconnection after a drop).

---

## Exact Pinout Tables

### Table 1 — Fence Node (ESP32-S3-CAM N16R8)

Defined in [`fence_node/fence_node.ino`](fence_node/fence_node.ino).

> **Built-in Camera Note:** The **OV3660** camera module is integrated directly onto the **ESP32-S3-CAM** board via its internal ribbon connector—**no external camera wiring is required**. GPIOs **`4–13`** and **`15–18`** are reserved internally for the camera and must not be reused for external peripherals.

| Subsystem | Signal / Pin | ESP32-S3 GPIO | Notes / `#define` |
|---|---|---|---|
| **5V Relay Module** | `IN` | **`GPIO 2`** | `#define RELAY_PIN 2`, `#define RELAY_ACTIVE_LOW true` (ON=`LOW`, OFF=`HIGH`; forced OFF at top of `setup()`) |
| **OV3660 Camera** *(built-in)* | `PWDN` / `RESET` | `-1` / `-1` | `#define PWDN_GPIO_NUM -1`, `#define RESET_GPIO_NUM -1` |
| **OV3660 Camera** *(built-in)* | `XCLK` | **`GPIO 15`** | `#define XCLK_GPIO_NUM 15` (20 MHz, internal ribbon) |
| **OV3660 Camera** *(built-in)* | `SIOD` (SDA) / `SIOC` (SCL) | **`GPIO 4`** / **`GPIO 5`** | `#define SIOD_GPIO_NUM 4`, `#define SIOC_GPIO_NUM 5` |
| **OV3660 Camera** *(built-in)* | `VSYNC` / `HREF` / `PCLK` | **`GPIO 6`** / **`GPIO 7`** / **`GPIO 13`** | `#define VSYNC_GPIO_NUM 6`, `HREF_GPIO_NUM 7`, `PCLK_GPIO_NUM 13` |
| **OV3660 Camera** *(built-in)* | `Y9`..`Y6` (D7..D4) | **`16, 17, 18, 12`** | `#define Y9_GPIO_NUM 16`, `Y8 17`, `Y7 18`, `Y6 12` |
| **OV3660 Camera** *(built-in)* | `Y5`..`Y2` (D3..D0) | **`10, 8, 9, 11`** | `#define Y5_GPIO_NUM 10`, `Y4 8`, `Y3 9`, `Y2 11` |

### Table 2 — Village Node (Standard ESP32)

Defined in [`village_node/village_node.ino`](village_node/village_node.ino) (reference sketch):

| Subsystem | Signal / Pin | ESP32 GPIO | Notes / `#define` |
|---|---|---|---|
| **Warning LED** | Anode (+ resistor) | **`GPIO 25`** | `#define ALERT_LED_PIN 25` (active-HIGH while `ALERT` active) |
| **Active Buzzer** | `+` | **`GPIO 27`** | `#define ALERT_BUZZER_PIN 27` (300 ms ON / 300 ms OFF non-blocking) |
| **Mute Button** | Switch to `GND` | **`GPIO 32`** | `#define MUTE_BTN_PIN 32` (`INPUT_PULLUP`; silences buzzer, keeps LED ON until `CLEAR`) |

### Table 3 — Reserved / Do-Not-Use Pins on ESP32-S3 N16R8

If you add extra peripherals to the ESP32-S3-CAM carrier board, **never** wire onto these reserved pins:

| Reserved Range | Function on ESP32-S3-CAM N16R8 | Consequence if Reused |
|---|---|---|
| **`GPIO 4–13, 15–18`** | Built-in OV3660 Camera internal interface (`SIOD`, `SIOC`, `VSYNC`, `HREF`, `Y2–Y9`, `PCLK`, `XCLK`) | Breaks camera capture or I2C SCCB init |
| **`GPIO 38–40`** | Onboard microSD card slot (`CLK`, `CMD`, `D0`) | Conflicts with SD card bus / pull-ups |
| **`GPIO 33–37`** | Internal OPI PSRAM / Octal Flash interface | Causes boot loops, crashes, or PSRAM failure |
| **`GPIO 19–20`** | Native USB (`USB_D-` / `USB_D+`) | Breaks native USB OTG interface |
| **`GPIO 0, 3, 45, 46`** | Hardware strapping pins | May prevent booting or flashing if pulled wrong |
| **`GPIO 2`** | Assigned to `RELAY_PIN` | Conflicts with relay control |
| **`GPIO 1`** | Fence voltage sense (ADC, `VOLTAGE_ADC_PIN`) | Breaks voltage drop/zero detection |
| **`GPIO 14`** | Fence-broken continuity loop to GND (`FENCE_LOOP_PIN`) | Breaks fence-broken detection |

---

## Setup & Flashing Steps

### 1. Required Arduino Core & Libraries
- **Board Package:** `esp32` by Espressif Systems (includes `WiFi.h`, `WiFiUdp.h`, `HTTPClient.h`, and `esp_camera.h`). No external third-party libraries are required.

### 2. Arduino IDE Board Settings & Flashing Note
- **For Fence Node (ESP32-S3-CAM N16R8):**
  - **USB Connection:** Plug the USB-C cable into the board's **UART / TTL** USB-C port (not the **OTG** port) for reliable flashing and standard Serial Monitor output at **`115200` baud**.
  - **Board:** `ESP32S3 Dev Module`
  - **Flash Size:** `16MB` (`16MB (128Mb)` for N16R8)
  - **PSRAM:** `OPI PSRAM` *(required — `fence_node.ino` and `02_test_camera.ino` use `CAMERA_FB_IN_PSRAM`)*
  - **Partition Scheme:** `Huge APP (3MB No OTA/1MB SPIFFS)` (prevents sketch size overflow with Wi-Fi + Camera)
  - **Serial Monitor:** `115200` baud (over the **UART / TTL** port)
- **For Village Node (Standard ESP32):**
  - **Board:** `ESP32 Dev Module`
  - **Upload Speed / Flash:** Default settings (`115200` baud Serial Monitor)

### 3. Configure Credentials for `fence_node`
```bash
cp firmware/fence_node/passwords.h.example firmware/fence_node/passwords.h
```
Edit `firmware/fence_node/passwords.h` with your 2.4 GHz Wi-Fi SSID, password, laptop server `/frame` URL (printed when starting `python run_server.py`), and Village ESP32 UDP target:
```cpp
#define WIFI_Name     "YOUR_WIFI_SSID"
#define WIFI_PASSWORD "YOUR_WIFI_PASSWORD"
#define API_ENDPOINT  "http://<YOUR_LAPTOP_IP>:5000/frame"
#define VILLAGE_IP    "255.255.255.255"
#define VILLAGE_PORT  4210
```

---

## Hardware Testing Order (Bring-Up Checklist)

Flash and verify each standalone test at **`115200` baud** in order before deploying the integrated firmware:

1. **Test 01 — Relay ([`01_test_relay.ino`](hardware_tests/01_test_relay/01_test_relay.ino))** *(Fence ESP32-S3)*
   - Cycles `GPIO 2` ON for 3 s and OFF for 3 s.
   - **Expected Serial Output:**
     ```text
     === [TEST 01] 5V Relay Module (GPIO 2) ===
     RELAY_ACTIVE_LOW = true (ON=LOW, OFF=HIGH)
     [RELAY] ON  (GPIO 2 = LOW)
     [RELAY] OFF (GPIO 2 = HIGH)
     ```
   - Verify the relay clicks when Serial prints `ON`. If inverted, set `#define RELAY_ACTIVE_LOW false` in both `01_test_relay.ino` and `fence_node.ino`.

2. **Test 02 — Camera & OPI PSRAM ([`02_test_camera.ino`](hardware_tests/02_test_camera/02_test_camera.ino))** *(Fence ESP32-S3)*
   - Confirms `psramFound()` and captures 1 VGA (`640x480`) JPEG frame per second.
   - **Expected Serial Output:**
     ```text
     === [TEST 02] OV3660 Camera & PSRAM ===
     [PASS] PSRAM detected: 8388608 bytes total, ... bytes free
     [CAM] Detected sensor PID: 0x3660
     [CAM] OV3660 auto-calibration applied (vflip=1, brightness=1, saturation=-1).
     [PASS] Camera initialized (VGA JPEG in PSRAM). Capturing 1 FPS...
     [CAM #1] 640x480 JPEG | ... bytes | capture=... ms | free PSRAM=... bytes
     ```
   - If `[FAIL] PSRAM NOT detected!`, set **Tools → PSRAM → OPI PSRAM** in Arduino IDE.

3. **Final Integration Deployment**
   - Start `python run_server.py` on the laptop.
   - Flash [`firmware/fence_node/fence_node.ino`](fence_node/fence_node.ino) to the Fence ESP32-S3-CAM.
   - Flash [`firmware/village_node/village_node.ino`](village_node/village_node.ino) (or your teammate's Wi-Fi receiver firmware) to the Village ESP32.
   - Confirm `[READY] Always-on streaming started.` on the Fence Node, live frames appearing on the laptop dashboard, and `[READY] Listening on UDP port 4210 for Fence Wi-Fi alerts...` on the Village Node.

---

## Extra Village Signals (UDP, port 4210)

`fence_node.ino` also sends fence-health signals; `esp32_receiver/esp32_receiver.ino` drives outputs:

| Packet | Receiver output |
|---|---|
| `ALERT\|FENCE01\|n` / `CLEAR\|...` | Red LED 25 + buzzer 27 |
| `FENCE_BROKEN` / `FENCE_OK` | Green LED 26 |
| `VOLTAGE_DROP` / `VOLTAGE_OK` | GPIO 33 |
| `VOLTAGE_ZERO` / `VOLTAGE_RESTORED` | GPIO 14 |

Calibrate `VOLTAGE_DROP_ADC` / `VOLTAGE_ZERO_ADC` in `fence_node.ino` to your divider.
