# Smart Elephant Fence (AI-Driven Intrusion Deterrence)

An intelligent perimeter deterrence system designed to mitigate human-elephant conflicts. The system operates via a **two-stage verification pipeline**: low-power physical motion detection (PIR) triggers edge camera capture, which is verified by an offline YOLO vision model and a finite state machine before energizing the fence or buzzer.

---

## Project Structure

```
elephant_fence/
├── ai/                          # AI Engine & Computer Vision
│   ├── __init__.py              # Python package interface
│   ├── ai_engine.py             # Elephant detector & 4-state finite state machine
│   └── models/
│       ├── yolo26n.pt           # Trained PyTorch YOLO model
│       └── yolo26n_openvino_model/ # OpenVINO optimized export
│
├── server/                      # Central Edge Processing Server
│   ├── __init__.py
│   └── server.py                # Flask server, live HUD overlay, video recorder
│
├── firmware/                    # Microcontroller Firmware
│   └── esp32_cam/
│       └── esp32_cam.ino        # ESP32-S3 camera + PIR + Relay Arduino sketch
│
├── tests/                       # Testing & Simulation Tools
│   └── test_ai_webcam.py        # Offline webcam/video test harness
│
├── run_server.py                # Quick launcher for the server
├── requirements.txt             # Python dependencies
└── .gitignore                   # Excludes binaries, recordings, and cache
```

---

## System Architecture

```
[Physical Perimeter]
        │
        ▼
  [PIR Sensor] (GPIO 1) ──(Motion Trigger)──► [ESP32-S3 Camera]
                                                     │
                                             (HTTP POST /frame)
                                                     │
                                                     ▼
                                          [PC / Edge Server]
                                          ┌───────────────────────┐
                                          │  YOLO26n AI Engine    │
                                          │ Elephant vs Non-Target│
                                          │ 5-Frame Hysteresis    │
                                          │ Finite State Machine  │
                                          └──────────┬────────────┘
                                                     │
                                       {"buzzer": true / false}
                                                     │
                                                     ▼
  [Buzzer / Fence Relay] (GPIO 2) ◄──────────────────┘
```

### Detection & State Machine Logic
- **`STANDBY`**: Fence safe, camera idle. Waiting for PIR motion.
- **`VERIFYING`**: PIR triggers camera streaming. The AI inspects a 5-frame sliding window. Requires **3/5 elephant hits** to activate. Non-target animals (cows, horses, dogs, people) are marked safe/ignored.
- **`LIVE`**: Elephant confirmed $\rightarrow$ Fence energized (`buzzer: true`).
- **`COOLDOWN`**: When the elephant leaves the frame, a 10-second timer begins. If the elephant re-enters, the system returns to `LIVE`. If clear for 10 seconds, it resets to `STANDBY` and turns the relay OFF.

---

## Hardware Setup & Pinout

### ESP32-S3-CAM Wiring
| Component | ESP32-S3 Pin | Notes |
|---|---|---|
| **PIR Motion Sensor (OUT)** | `GPIO 1` | Senses physical movement |
| **Relay Module (IN)** | `GPIO 2` | Active-LOW relay module |
| **VCC / GND** | `5V / GND` | Ensure stable 5V / 2A power supply |

### Firmware Configuration
In [`firmware/esp32_cam/esp32_cam.ino`](firmware/esp32_cam/esp32_cam.ino):
1. Update Wi-Fi credentials:
   ```cpp
   const char* WIFI_SSID  = "YOUR_WIFI_SSID";
   const char* WIFI_PASS  = "YOUR_WIFI_PASSWORD";
   ```
2. Update the PC server IP address:
   ```cpp
   const char* SERVER_URL = "http://<YOUR_COMPUTER_IP>:5000/frame";
   ```
3. Flash using Arduino IDE (select **ESP32S3 Dev Module**, Enable **PSRAM: OPI PSRAM**).

---

## Installation & Usage

### 1. Install Dependencies
```bash
pip install -r requirements.txt
```

### 2. Run the Server
Launch the central processing server from the project root:
```bash
python run_server.py
```
*or directly:*
```bash
python server/server.py
```

**Keyboard Controls during Live Stream:**
- `a`: Toggle AI Auto-Mode (automatic elephant verification).
- `b`: Manually force Relay/Buzzer ON.
- `n`: Manually force Relay/Buzzer OFF.
- `q`: Quit server.

All motion events and continuous streams are automatically recorded as 5-second video clips to `recordings/YYYYMMDD_HHMMSS.mp4`.

---

### 3. Test Offline with a Webcam or Video
You can test the AI detector and state machine without the ESP32 hardware:
```bash
python tests/test_ai_webcam.py --source 0
```
- Press **`m`** in the window to simulate a 5-second PIR motion trigger.
- Press **`q`** to quit.
