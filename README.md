# Smart Elephant Fence (Always-On Vision + 433 MHz LoRa Village Alert)

An intelligent perimeter deterrence and early-warning system designed to mitigate human-elephant conflicts. An **ESP32-S3-CAM** continuously streams VGA frames over HTTP/1.1 keep-alive to a laptop edge server running offline **YOLO26n** (OpenVINO-accelerated with adaptive FPS throttling). When an elephant is confirmed, the fence node energizes the local deterrent relay and broadcasts a **433 MHz LoRa (SX1278 Ra-02)** alert to a remote **Village ESP32** receiver.

---

## Module Documentation

- **[AI Vision & Decision Engine (`ai/README.md`)](ai/README.md)** — YOLO26n OpenVINO/PyTorch detection, non-target filtering, 3-state `FenceStateMachine`, and threshold tuning.
- **[Always-On Edge Server (`server/README.md`)](server/README.md)** — HTTP/1.1 `POST /frame` API contract, adaptive FPS throttling, live hotkeys, event-only video recording, and mock client testing.
- **[Microcontroller Firmware & Wiring (`firmware/README.md`)](firmware/README.md)** — Complete Fence & Village ESP32 pinout tables, reserved ESP32-S3 N16R8 pins, 3.3V/antenna safety warnings, flashing settings, and `01` → `04` hardware bring-up checklist.

---

## Project Structure

```text
elephant_fence/
├── ai/
│   ├── __init__.py
│   ├── ai_engine.py              # ElephantDetector (OpenVINO/PT) & 3-state FSM
│   └── models/
│       ├── yolo26n.pt            # PyTorch fallback model
│       └── yolo26n_openvino_model/ # Preferred OpenVINO IR export
├── server/
│   ├── __init__.py
│   └── server.py                 # Always-on Flask edge server + event-only recorder
├── firmware/
│   ├── fence_node/
│   │   ├── fence_node.ino        # ESP32-S3-CAM + Relay (GPIO 2) + SX1278 LoRa TX
│   │   └── passwords.h.example   # Copy to passwords.h with Wi-Fi & server URL
│   ├── village_node/
│   │   └── village_node.ino      # ESP32 + SX1278 LoRa RX + LED/Buzzer/Mute
│   └── hardware_tests/
│       ├── 01_test_relay/01_test_relay.ino
│       ├── 02_test_camera/02_test_camera.ino
│       ├── 03_test_lora_tx/03_test_lora_tx.ino
│       └── 04_test_lora_rx/04_test_lora_rx.ino
├── tests/
│   ├── test_ai_webcam.py         # Offline webcam/video harness (3-state FSM)
│   ├── test_fsm.py               # Unit tests for FSM, OpenVINO & server JSON contract
│   ├── test_mock_esp32_client.py # Persistent HTTP/1.1 mock ESP32 frame sender
│   └── test_video_recorder.py    # Unit tests for 5s event clip pacing
├── run_server.py                 # Quick launcher for server/server.py
├── requirements.txt
└── README.md
```

---

## System Architecture

```text
[Fence Perimeter: ESP32-S3-CAM]
  │  Captures VGA JPEG (OV3660, PSRAM)
  │  HTTP POST /frame (HTTP/1.1 Keep-Alive)
  ▼
[Laptop Edge Server (server/server.py)]
  ├── Adaptive YOLO26n (~3.5 FPS in idle MONITORING, full speed on hit/LIVE/COOLDOWN)
  ├── 3-State FSM: MONITORING -> LIVE -> COOLDOWN
  ├── Event-only 5s MP4 recording (+2s pre-event buffer) to recordings/
  │
  │  JSON Reply: {"fence": true|false, "state": "MONITORING|LIVE|COOLDOWN", "alert_seq": N}
  ▼
[Fence ESP32-S3-CAM]
  ├── Local 5V Relay (GPIO 2, active-LOW) + 15s HTTP/Wi-Fi Watchdog
  └── 433 MHz LoRa SX1278 TX (edge-triggered ALERT/CLEAR + 10s heartbeat while LIVE)
        │
        │  433 MHz RF (SF7, BW 125 kHz, SyncWord 0xF3)
        ▼
[Village ESP32 Node]
  ├── Warning LED (GPIO 25) + Non-blocking 300ms Buzzer (GPIO 27)
  ├── Mute Button (GPIO 32, silences buzzer until CLEAR)
  └── 60s Link-Timeout Auto-Clear Watchdog
```

### 3-State Finite State Machine (`FenceState`)
- **`MONITORING`**: Always-on continuous vision, fence SAFE (`fence: false`). Evaluates incoming frames in a 5-frame sliding window and requires **3/5 elephant hits** (`conf >= 0.45`) to enter `LIVE`. Non-target classes (`person`, `dog`, `horse`, `sheep`, `cow`, `bear`) are rendered in green as `[SAFE/IGNORED]` and never trigger the fence.
- **`LIVE`**: Fence ENERGIZED (`fence: true`). `alert_seq` increments on transition into `LIVE`.
- **`COOLDOWN`**: Entered when the elephant leaves the frame; keeps `fence: true` for `10.0s`. If the elephant re-enters, cooldown is cancelled and the system returns to `LIVE`. After 10s clear, returns to `MONITORING` (`fence: false`) and increments `alert_seq`.

---

## Hardware Pinout Tables

> **Important LoRa Safety Notes:**
> - **Never** power up or transmit on an SX1278 Ra-02 without a 433 MHz antenna (or 17.3 cm solid wire quarter-wave whip) connected.
> - Power both SX1278 modules strictly from **3.3V** (never 5V).

### 1. Fence Node — ESP32-S3-CAM N16R8 (`fence_node.ino`)
> **Built-in Camera & Flashing Note:**
> - The **OV3660** camera is built into the ESP32-S3-CAM board (no external camera wiring required; GPIOs **`4–13`** and **`15–18`** are reserved internally).
> - Plug your USB-C cable into the board's **UART / TTL** port (not the **OTG** port) for standard Serial Monitor output at **`115200` baud**.
> - **Arduino IDE Settings:** `ESP32S3 Dev Module`, **Flash Size:** `16MB`, **PSRAM:** `OPI PSRAM`.

| Component | Pin / Signal | ESP32-S3 GPIO | Notes |
|---|---|---|---|
| **5V Relay Module** | `IN` | `GPIO 2` | Active-LOW (`RELAY_ACTIVE_LOW = true`), safe OFF at boot |
| **OV3660 Camera** *(built-in)* | `XCLK / SIOD / SIOC` | `15 / 4 / 5` | Built-in internal ribbon SCCB/clock pins (reserved) |
| **OV3660 Camera** *(built-in)* | `VSYNC / HREF / PCLK` | `6 / 7 / 13` | Built-in frame sync & pixel clock (reserved) |
| **OV3660 Camera** *(built-in)* | `Y9..Y2` | `16, 17, 18, 12, 10, 8, 9, 11` | Built-in 8-bit parallel data bus (`FRAMESIZE_VGA`, PSRAM, reserved) |
| **SX1278 Ra-02 (LoRa)** | `SCK` | `GPIO 14` | Conflict-free `#define LORA_SCK`; avoids camera (`4-13, 15-18`), microSD (`38-40`), PSRAM (`33-37`), USB (`19-20`), strapping (`0/3/45/46`), relay (`2`) |
| **SX1278 Ra-02 (LoRa)** | `MISO` | `GPIO 21` | Conflict-free `#define LORA_MISO` |
| **SX1278 Ra-02 (LoRa)** | `MOSI` | `GPIO 47` | Conflict-free `#define LORA_MOSI` |
| **SX1278 Ra-02 (LoRa)** | `NSS (CS)` | `GPIO 41` | Conflict-free `#define LORA_CS` |
| **SX1278 Ra-02 (LoRa)** | `RST` | `GPIO 42` | Conflict-free `#define LORA_RST` |
| **SX1278 Ra-02 (LoRa)** | `DIO0` | `GPIO 1` | Conflict-free `#define LORA_DIO0` |

### 2. Village Node — Standard ESP32 (`village_node.ino`)

| Component | Pin / Signal | ESP32 GPIO | Notes |
|---|---|---|---|
| **SX1278 Ra-02 (LoRa)** | `SCK` | `GPIO 18` | Standard ESP32 VSPI SCK |
| **SX1278 Ra-02 (LoRa)** | `MISO` | `GPIO 19` | Standard ESP32 VSPI MISO |
| **SX1278 Ra-02 (LoRa)** | `MOSI` | `GPIO 23` | Standard ESP32 VSPI MOSI |
| **SX1278 Ra-02 (LoRa)** | `NSS (CS)` | `GPIO 5` | Standard ESP32 VSPI CS |
| **SX1278 Ra-02 (LoRa)** | `RST` | `GPIO 14` | LoRa reset |
| **SX1278 Ra-02 (LoRa)** | `DIO0` | `GPIO 26` | Packet interrupt pin |
| **Warning LED** | Anode (+ resistor) | `GPIO 25` | Active-HIGH during `ALERT` |
| **Active Buzzer** | `+` | `GPIO 27` | Non-blocking 300ms ON / 300ms OFF alarm |
| **Mute Button** | Switch to `GND` | `GPIO 32` | Optional `INPUT_PULLUP`; silences buzzer until `CLEAR` |

*(Required Arduino libraries: `sandeepmistry/LoRa` and ESP32 Arduino Core with `esp_camera`.)*

---

## Hardware Testing Order (`01` → `04`)

Verify each subsystem in isolation before flashing `fence_node.ino` and `village_node.ino`:

1. **`01_test_relay`** (`firmware/hardware_tests/01_test_relay/01_test_relay.ino`):
   Flashes onto the Fence ESP32-S3 and toggles `GPIO 2` ON (3s) / OFF (3s) to confirm relay polarity (`RELAY_ACTIVE_LOW`).
2. **`02_test_camera`** (`firmware/hardware_tests/02_test_camera/02_test_camera.ino`):
   Verifies OPI PSRAM detection and captures 1 VGA JPEG frame/sec, logging byte size, capture latency, and free PSRAM.
3. **`03_test_lora_tx`** (`firmware/hardware_tests/03_test_lora_tx/03_test_lora_tx.ino`) + **`04_test_lora_rx`** (`firmware/hardware_tests/04_test_lora_rx/04_test_lora_rx.ino`):
   Flash `03` to the Fence ESP32-S3 and `04` to the Village ESP32 (both with 433 MHz antennas attached and 3.3V power). Confirm `PING|FENCE01|<counter>` arrives with RSSI/SNR logs and LED/buzzer chirp.
4. **Full Firmware Deployment**:
   - Copy `firmware/fence_node/passwords.h.example` to `firmware/fence_node/passwords.h` and set `WIFI_Name`, `WIFI_PASSWORD`, and `API_ENDPOINT`.
   - Flash `firmware/fence_node/fence_node.ino` to the Fence ESP32-S3-CAM and `firmware/village_node/village_node.ino` to the Village ESP32.

---

## Installation & Running

### 1. Install Python Dependencies
```bash
pip install -r requirements.txt
```

### 2. Start the Always-On Edge Server
```bash
python run_server.py
```
Optional direct webcam simulation mode:
```bash
python run_server.py --webcam
```

**Live Server Hotkeys:**
- `W`: Toggle local PC webcam simulation mode
- `A`: Toggle Elephant AI Auto-Mode (enabled by default)
- `B`: Force Fence ON (pauses AI auto-mode)
- `N`: Force Fence OFF (pauses AI auto-mode)
- `Q`: Quit server

Event clips (5-second MP4s with a 2-second pre-event buffer) are saved to `recordings/` only while the fence is `LIVE`/`COOLDOWN`.

### 3. Software & Mock Hardware Tests
Run the full automated unit test suite:
```bash
python -m unittest discover -s tests
```

Simulate an ESP32-S3-CAM stream against a running `run_server.py`:
```bash
python tests/test_mock_esp32_client.py --count 30 --fps 10
# Or stream a local video/image:
python tests/test_mock_esp32_client.py --source path/to/elephant.mp4 --fps 10
```

Run the standalone offline AI + 3-state FSM harness with a webcam or video:
```bash
python tests/test_ai_webcam.py --source 0
```
