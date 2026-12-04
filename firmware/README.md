# Microcontroller Firmware & Hardware Wiring (`firmware/`)

Embedded Arduino firmware for the two-node **Smart Elephant Fence** hardware architecture and its standalone component verification suite.

---

## Job of This Folder

| Subfolder / File | Board | Role |
|---|---|---|
| [`fence_node/fence_node.ino`](fence_node/fence_node.ino) | **ESP32-S3-CAM (N16R8)** | Continuously captures VGA JPEG frames (`OV3660`) and posts them over HTTP/1.1 keep-alive to `server/server.py`. Drives the local **5V Relay (`GPIO 2`)**, transmits edge-triggered **433 MHz LoRa** alerts (`ALERT|FENCE01|<seq>` / `CLEAR|FENCE01|<seq>` + 10 s heartbeat while `LIVE`), and enforces a **15 s fail-safe watchdog** (`CLEAR|FENCE01|WATCHDOG`) if Wi-Fi drops or HTTP 200 replies stop. |
| [`fence_node/passwords.h.example`](fence_node/passwords.h.example) | — | Template defining `WIFI_Name`, `WIFI_PASSWORD`, and `API_ENDPOINT`. Copy to `passwords.h` (gitignored) before flashing `fence_node.ino`. |
| [`village_node/village_node.ino`](village_node/village_node.ino) | **Standard ESP32** | Listens on **433 MHz LoRa (`SX1278`)** for `ALERT` / `CLEAR` packets. Activates Warning LED (`GPIO 25`), pulses active buzzer in a non-blocking 300 ms pattern (`GPIO 27`), supports local buzzer mute (`GPIO 32`), logs RSSI/SNR to Serial, and auto-clears after 60 s (`AUTO_CLEAR_TIMEOUT_MS = 60000`) if link/heartbeat is lost. |
| [`hardware_tests/`](hardware_tests/) | Both boards | Four isolated test sketches (`01_test_relay` through `04_test_lora_rx`) to verify every hardware subsystem before integrating. |

---

## Electrical Safety Warnings

> **CRITICAL — READ BEFORE POWERING ON:**
> 1. **3.3V ONLY for SX1278 Ra-02:** Power both LoRa modules strictly from **3.3V** (connecting `VCC` to `5V` permanently destroys the SX1278). Add a **100 µF capacitor** across `3.3V` and `GND` near the Ra-02 if Wi-Fi/TX current spikes cause brownouts.
> 2. **NEVER Power LoRa Without an Antenna:** Always solder or attach a 433 MHz antenna (or a 17.3 cm solid-wire quarter-wave whip) to **both** SX1278 Ra-02 modules before powering on or transmitting; transmitting into an open RF port can damage the PA stage.
> 3. **5V Relay & Deterrent Load Power:** Power the 5V relay coil and mini-fence LED strip from a stable **5V** rail that shares a common **`GND`** with the ESP32-S3-CAM.

---

## Exact Pinout Tables

### Table 1 — Fence Node (ESP32-S3-CAM N16R8)

Defined in [`fence_node/fence_node.ino`](fence_node/fence_node.ino).

> **Built-in Camera Note:** The **OV3660** camera module is integrated directly onto the **ESP32-S3-CAM** board via its internal ribbon connector—**no external camera wiring is required**. GPIOs **`4–13`** and **`15–18`** are reserved internally for the camera and must not be reused for external peripherals. LoRa SPI is placed on conflict-free GPIOs (`14, 21, 47, 41, 42, 1`), avoiding the onboard microSD card pins (`38–40`).

| Subsystem | Signal / Pin | ESP32-S3 GPIO | Notes / `#define` |
|---|---|---|---|
| **5V Relay Module** | `IN` | **`GPIO 2`** | `#define RELAY_PIN 2`, `#define RELAY_ACTIVE_LOW true` (ON=`LOW`, OFF=`HIGH`; forced OFF at top of `setup()`) |
| **OV3660 Camera** *(built-in)* | `PWDN` / `RESET` | `-1` / `-1` | `#define PWDN_GPIO_NUM -1`, `#define RESET_GPIO_NUM -1` |
| **OV3660 Camera** *(built-in)* | `XCLK` | **`GPIO 15`** | `#define XCLK_GPIO_NUM 15` (20 MHz, internal ribbon) |
| **OV3660 Camera** *(built-in)* | `SIOD` (SDA) / `SIOC` (SCL) | **`GPIO 4`** / **`GPIO 5`** | `#define SIOD_GPIO_NUM 4`, `#define SIOC_GPIO_NUM 5` |
| **OV3660 Camera** *(built-in)* | `VSYNC` / `HREF` / `PCLK` | **`GPIO 6`** / **`GPIO 7`** / **`GPIO 13`** | `#define VSYNC_GPIO_NUM 6`, `HREF_GPIO_NUM 7`, `PCLK_GPIO_NUM 13` |
| **OV3660 Camera** *(built-in)* | `Y9`..`Y6` (D7..D4) | **`16, 17, 18, 12`** | `#define Y9_GPIO_NUM 16`, `Y8 17`, `Y7 18`, `Y6 12` |
| **OV3660 Camera** *(built-in)* | `Y5`..`Y2` (D3..D0) | **`10, 8, 9, 11`** | `#define Y5_GPIO_NUM 10`, `Y4 8`, `Y3 9`, `Y2 11` |
| **SX1278 Ra-02 (LoRa)** | `VCC` / `GND` | **`3.3V`** / **`GND`** | Strictly 3.3V (never 5V) |
| **SX1278 Ra-02 (LoRa)** | `SCK` | **`GPIO 14`** | `#define LORA_SCK 14` (unshared free GPIO) |
| **SX1278 Ra-02 (LoRa)** | `MISO` | **`GPIO 21`** | `#define LORA_MISO 21` (unshared free GPIO) |
| **SX1278 Ra-02 (LoRa)** | `MOSI` | **`GPIO 47`** | `#define LORA_MOSI 47` (unshared free GPIO) |
| **SX1278 Ra-02 (LoRa)** | `NSS` (`CS`) | **`GPIO 41`** | `#define LORA_CS 41` (unshared free GPIO) |
| **SX1278 Ra-02 (LoRa)** | `RST` | **`GPIO 42`** | `#define LORA_RST 42` (unshared free GPIO) |
| **SX1278 Ra-02 (LoRa)** | `DIO0` | **`GPIO 1`** | `#define LORA_DIO0 1` (unshared free GPIO) |

*(RF Settings on both nodes: `433E6` Hz, `SyncWord = 0xF3`, `SF = 7`, `BW = 125E3` Hz; `LORA_TX_POWER_DBM = 10` for tabletop demo, raise to `17–20` for field range.)*

### Table 2 — Village Node (Standard ESP32)

Defined in [`village_node/village_node.ino`](village_node/village_node.ino):

| Subsystem | Signal / Pin | ESP32 GPIO | Notes / `#define` |
|---|---|---|---|
| **SX1278 Ra-02 (LoRa)** | `VCC` / `GND` | **`3.3V`** / **`GND`** | Strictly 3.3V (never 5V) |
| **SX1278 Ra-02 (LoRa)** | `SCK` | **`GPIO 18`** | `#define LORA_SCK 18` (VSPI SCK) |
| **SX1278 Ra-02 (LoRa)** | `MISO` | **`GPIO 19`** | `#define LORA_MISO 19` (VSPI MISO) |
| **SX1278 Ra-02 (LoRa)** | `MOSI` | **`GPIO 23`** | `#define LORA_MOSI 23` (VSPI MOSI) |
| **SX1278 Ra-02 (LoRa)** | `NSS` (`CS`) | **`GPIO 5`** | `#define LORA_CS 5` (VSPI CS) |
| **SX1278 Ra-02 (LoRa)** | `RST` | **`GPIO 14`** | `#define LORA_RST 14` |
| **SX1278 Ra-02 (LoRa)** | `DIO0` | **`GPIO 26`** | `#define LORA_DIO0 26` |
| **Warning LED** | Anode (+ resistor) | **`GPIO 25`** | `#define ALERT_LED_PIN 25` (active-HIGH while `ALERT` active) |
| **Active Buzzer** | `+` | **`GPIO 27`** | `#define ALERT_BUZZER_PIN 27` (300 ms ON / 300 ms OFF non-blocking) |
| **Mute Button** | Switch to `GND` | **`GPIO 32`** | `#define MUTE_BTN_PIN 32` (`INPUT_PULLUP`; silences buzzer, keeps LED ON until `CLEAR`) |

### Table 3 — Reserved / Do-Not-Use Pins on ESP32-S3 N16R8

If your ESP32-S3-CAM carrier board exposes different header pins and you need to reassign any `LORA_*` `#define`, **never** wire onto these reserved pins:

| Reserved Range | Function on ESP32-S3-CAM N16R8 | Consequence if Reused |
|---|---|---|
| **`GPIO 4–13, 15–18`** | Built-in OV3660 Camera internal interface (`SIOD`, `SIOC`, `VSYNC`, `HREF`, `Y2–Y9`, `PCLK`, `XCLK`) | Breaks camera capture or I2C SCCB init |
| **`GPIO 38–40`** | Onboard microSD card slot (`CLK`, `CMD`, `D0`) | Conflicts with SD card bus / pull-ups |
| **`GPIO 33–37`** | Internal OPI PSRAM / Octal Flash interface | Causes boot loops, crashes, or PSRAM failure |
| **`GPIO 19–20`** | Native USB (`USB_D-` / `USB_D+`) | Breaks native USB OTG interface |
| **`GPIO 0, 3, 45, 46`** | Hardware strapping pins | May prevent booting or flashing if pulled wrong |
| **`GPIO 2`** | Assigned to `RELAY_PIN` | Conflicts with relay control |

---

## Setup & Flashing Steps

### 1. Required Arduino Core & Libraries
- **Board Package:** `esp32` by Espressif Systems (includes `WiFi.h`, `HTTPClient.h`, `SPI.h`, and `esp_camera.h`).
- **LoRa Library:** **`LoRa`** by **Sandeep Mistry** (`sandeepmistry/LoRa`, install via Arduino IDE Library Manager).

### 2. Arduino IDE Board Settings & Flashing Note
- **For Fence Node (ESP32-S3-CAM N16R8):**
  - **USB Connection:** Plug the USB-C cable into the board's **UART / TTL** USB-C port (not the **OTG** port) for reliable flashing and standard Serial Monitor output at **`115200` baud**.
  - **Board:** `ESP32S3 Dev Module`
  - **Flash Size:** `16MB` (`16MB (128Mb)` for N16R8)
  - **PSRAM:** `OPI PSRAM` *(required — `fence_node.ino` and `02_test_camera.ino` use `CAMERA_FB_IN_PSRAM`)*
  - **Partition Scheme:** `Huge APP (3MB No OTA/1MB SPIFFS)` (prevents sketch size overflow with Wi-Fi + Camera + LoRa)
  - **Serial Monitor:** `115200` baud (over the **UART / TTL** port)
- **For Village Node (Standard ESP32):**
  - **Board:** `ESP32 Dev Module`
  - **Upload Speed / Flash:** Default settings (`115200` baud Serial Monitor)

### 3. Configure Credentials for `fence_node`
```bash
cp firmware/fence_node/passwords.h.example firmware/fence_node/passwords.h
```
Edit `firmware/fence_node/passwords.h` with your 2.4 GHz Wi-Fi SSID, password, and the laptop server's `/frame` URL (printed when starting `python run_server.py`):
```cpp
#define WIFI_Name     "YOUR_WIFI_SSID"
#define WIFI_PASSWORD "YOUR_WIFI_PASSWORD"
#define API_ENDPOINT  "http://<YOUR_LAPTOP_IP>:5000/frame"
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

3. **Test 03 & Test 04 — 433 MHz LoRa Link ([`03_test_lora_tx.ino`](hardware_tests/03_test_lora_tx/03_test_lora_tx.ino) + [`04_test_lora_rx.ino`](hardware_tests/04_test_lora_rx/04_test_lora_rx.ino))** *(Both Boards, antennas attached, 3.3V)*
   - Flash `03_test_lora_tx.ino` onto the **Fence ESP32-S3** and `04_test_lora_rx.ino` onto the **Village ESP32**.
   - **Expected TX Serial Output (Fence Node, every 2 s):**
     ```text
     === [TEST 03] LoRa SX1278 433 MHz TX (Fence Node) ===
     [PASS] SX1278 TX ready at 433 MHz. Sending PING every 2s...
     [TX OK] PING|FENCE01|1
     ```
   - **Expected RX Serial Output (Village Node, accompanied by LED flash + 100 ms buzzer chirp):**
     ```text
     === [TEST 04] LoRa SX1278 433 MHz RX (Village Node) ===
     [PASS] SX1278 RX ready at 433 MHz. Waiting for PING packets...
     [RX] 'PING|FENCE01|1' | RSSI: -45 dBm | SNR: 9.75 dB
     ```

4. **Final Integration Deployment**
   - Start `python run_server.py` on the laptop.
   - Flash [`firmware/fence_node/fence_node.ino`](fence_node/fence_node.ino) to the Fence ESP32-S3-CAM.
   - Flash [`firmware/village_node/village_node.ino`](village_node/village_node.ino) to the Village ESP32.
   - Confirm `[READY] Always-on streaming started.` on the Fence Node, live frames appearing on the laptop dashboard, and `[READY] Listening for 433 MHz LoRa alerts...` on the Village Node.
