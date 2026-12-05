# Always-On Edge Server (`server/`)

The central Flask + OpenCV processing service running on the laptop. It receives continuous VGA JPEG frames from the Fence ESP32-S3-CAM, runs adaptive-FPS YOLO26n inference via `ai/`, renders a live monitoring dashboard, records event-only video clips, and returns real-time relay/alert control decisions.

---

## Job of This Folder

1. **HTTP/1.1 Keep-Alive Receiver:** Sets `WSGIRequestHandler.protocol_version = "HTTP/1.1"` and exposes `POST /frame` and `GET /health` on port `5000` (`0.0.0.0:5000`) so the ESP32-S3 reuses a single persistent TCP socket.
2. **Adaptive FPS Throttling (Long-Run Thermal Protection):** While the FSM is in `MONITORING` with `0` hits in the 5-frame window, YOLO inference is throttled to **~3.5 FPS** (`MIN_MONITOR_INTERVAL_S = 0.28` s) to prevent laptop overheating during multi-hour operation. As soon as any elephant hit occurs (`hits >= 1`) or the state is `LIVE`/`COOLDOWN`, inference switches immediately to full speed.
3. **Stream-Idle Watchdog:** If no ESP32 frame arrives for more than `STREAM_IDLE_TIMEOUT_S = 5.0` s, the main loop keeps ticking `fsm.update(frame_result=None)` so `LIVE`/`COOLDOWN` expires cleanly back to `MONITORING` without getting stuck energized.
4. **Event-Only Video Recording (`VideoClipRecorder`):** Saves 5-second MP4 clips (`VIDEO_DURATION = 5.0`, `REC_FPS = 10`) to `recordings/` **only** when `decision.fence_live` is `True`, flushing a 2-second pre-event `collections.deque` buffer (`PRE_EVENT_BUFFER_S = 2.0`) upon entering `LIVE` and calling `recorder.finalize()` on returning to `MONITORING` or going idle.

### File Breakdown
- [`__init__.py`](__init__.py): Package marker for `server`.
- [`server.py`](server.py): Flask HTTP/1.1 endpoints, `VideoClipRecorder`, `render_standby_dashboard()`, adaptive inference loop, OpenCV HUD display (`cv2.waitKey(1)`), and hotkey handling.

---

## HTTP API Contract

### `POST /frame`
- **Request:** Raw JPEG image bytes in the HTTP body with `Content-Type: image/jpeg` (and `Connection: keep-alive`).
- **Response (`200 OK`):**
  ```json
  {
    "fence": false,
    "state": "MONITORING",
    "alert_seq": 0
  }
  ```
  - `fence` (`bool`): `true` when the Fence ESP32-S3 should energize the relay (`LIVE` or `COOLDOWN`), `false` when safe (`MONITORING`).
  - `state` (`str`): Current FSM state (`"MONITORING"`, `"LIVE"`, or `"COOLDOWN"`).
  - `alert_seq` (`int`): Monotonically incrementing counter that steps whenever `fence` transitions `false -> true` or `true -> false` (used by `fence_node.ino` to trigger edge Wi-Fi UDP broadcasts to the Village ESP32).
- **Invalid Image (`400 Bad Request`):** Returned if `cv2.imdecode` fails, with the current `{"fence": bool, "state": str, "alert_seq": int}` payload.

### `GET /health`
Returns server status and counters:
```json
{
  "status": "ok",
  "fence": false,
  "state": "MONITORING",
  "alert_seq": 0,
  "total_frames": 0,
  "auto_mode": true
}
```

---

## How to Use & Test

### 1. Launch the Edge Server
From the repository root:
```bash
# Normal ESP32-S3-CAM listening mode (http://<LOCAL_IP>:5000/frame)
python run_server.py

# Start directly in local PC webcam simulation mode
python run_server.py --webcam
```

### 2. Live Keyboard Controls (OpenCV Window)
| Key | Action | Behavior |
|---|---|---|
| **`[W]`** | Toggle Webcam Simulation | Switches local webcam capture (`cv2.VideoCapture(0)`) ON/OFF when no ESP32 stream is active (webcam simulation frames are not written to `recordings/`). |
| **`[A]`** | Toggle AI Auto-Mode | Enables/disables automatic `ElephantDetector` + `FenceStateMachine` control (ON by default). |
| **`[B]`** | Force Fence ON | Pauses AI Auto-Mode, sets `fence = true` (`state = "LIVE"`), and increments `alert_seq` if transitioning from OFF. |
| **`[N]`** | Force Fence OFF | Pauses AI Auto-Mode, resets the FSM to `MONITORING`, sets `fence = false`, and increments `alert_seq` if transitioning from ON. |
| **`[Q]`** | Quit Server | Finalizes any active event recording, releases the webcam, and closes the server window. |

### 3. Test Throughput & Recording Without Hardware
With `python run_server.py` running in one terminal, stream dummy VGA JPEGs or local media over a persistent `requests.Session()` (`HTTP/1.1 keep-alive`):

```bash
# Send 30 synthetic VGA JPEG frames at 10 FPS
python tests/test_mock_esp32_client.py --count 30 --fps 10

# Stream a local elephant video or image at max speed (--fps 0)
python tests/test_mock_esp32_client.py --source path/to/elephant.mp4 --count 60 --fps 0
```

**Mock Client Flags (`tests/test_mock_esp32_client.py`):** `--url` (default `http://127.0.0.1:5000/frame`), `--source` (image/video path or `None` for dummy VGA JPEG), `--count` (default `30`), `--fps` (default `10.0`), `--quality` (default `80`).

Test 5-second MP4 pacing and early-idle finalization directly via:
```bash
python -m unittest tests/test_video_recorder.py -v
```

### 4. Recordings & Long-Run Behavior
- **Event Clips Location:** Saved under `recordings/YYYYMMDD_HHMMSS.mp4` at `10` FPS (`50` frames per `5.0` s clip). Empty `MONITORING` footage is **not** written to disk; in AI Auto-Mode only `LIVE`/`COOLDOWN` events (plus the preceding 2 s `pre_event_buffer`) are recorded, and in Manual Mode (`[B]`) frames are recorded while `fence = true` (webcam simulation frames are never recorded).
- **Thermal Stability:** In `MONITORING` with 0 recent hits, inference runs at most once every `0.28` s (~3.5 FPS) while the UI stays responsive via `cv2.waitKey(1)`.
