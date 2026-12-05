# AI Vision & Decision Engine (`ai/`)

Offline computer-vision detection and temporal state-machine logic for the Smart Elephant Fence. This module runs continuously on the laptop edge server (always-on continuous vision) to distinguish elephants from humans and livestock before energizing the fence.

---

## Job of This Folder

1. **Offline Elephant Detection (`ElephantDetector`):** Runs YOLO26n locally on CPU to detect elephants (`ELEPHANT_CLASS_ID = 20`) while filtering and annotating common non-target classes (`person`, `dog`, `horse`, `sheep`, `cow`, `bear`) in green as `[SAFE/IGNORED]` so they never trigger the fence.
2. **3-State Finite State Machine (`FenceStateMachine`):** Smooths single-frame noise and manages deterrence hysteresis across three states:
   - **`MONITORING`** (`fence_live = False`): Always-on continuous inspection. Evaluates frames in a 5-frame sliding window (`window_size = 5`) and requires **`3/5` elephant hits** (`confirm_hits = 3`) to transition to `LIVE`.
   - **`LIVE`** (`fence_live = True`): Elephant confirmed; fence energized and `alert_seq` incremented (`False -> True`). Emits `command = "KEEP_ALIVE"` every `heartbeat_interval_s = 5.0` seconds while the elephant remains in frame.
   - **`COOLDOWN`** (`fence_live = True`): Entered when an elephant leaves the frame (or `frame_result=None` when frames stop arriving). Keeps the fence energized for `cooldown_s = 10.0` seconds. If an elephant re-enters, cooldown is cancelled and the FSM returns to `LIVE` (without changing `alert_seq`). After 10 s clear, returns to `MONITORING` (`fence_live = False`) and increments `alert_seq`.

---

## File Breakdown

| File / Directory | Purpose |
|---|---|
| [`__init__.py`](__init__.py) | Public Python package exports: `ElephantDetector`, `FenceStateMachine`, `FenceState`, `Detection`, `FrameResult`, and `DecisionOutput`. |
| [`ai_engine.py`](ai_engine.py) | Implements `resolve_model_path()`, `ElephantDetector` (inference, warmup, OpenCV HUD `draw_overlay()`), and `FenceStateMachine` (3-state FSM + `alert_seq` counter). |
| [`models/`](models/) | Contains `yolo26n_openvino_model/` (`yolo26n.xml`, `yolo26n.bin`, `metadata.yaml`) and `yolo26n.pt`. When `model_path=None`, `resolve_model_path()` automatically selects `yolo26n_openvino_model/` if that directory exists for faster CPU inference, falling back to `yolo26n.pt` otherwise. |

---

## How to Use & Test

### 1. Run Standalone Webcam or Video Test Harness
Test `ElephantDetector` and the 3-state `FenceStateMachine` offline (with ~3.5 FPS adaptive throttling during idle `MONITORING`, full speed on detection):

```bash
# Default laptop webcam (index 0)
python tests/test_ai_webcam.py --source 0

# Local test video with custom thresholds
python tests/test_ai_webcam.py --source path/to/video.mp4 --conf 0.45 --imgsz 480 --cooldown 10.0
```

**CLI Flags for `tests/test_ai_webcam.py`:**
- `--source`: Webcam index (`0`) or path to a video file (default: `0`).
- `--model`: Explicit path to an OpenVINO model directory or `.pt` file (default: `None`, auto-prefers `ai/models/yolo26n_openvino_model`).
- `--conf`: Elephant confidence threshold (default: `0.45`).
- `--imgsz`: YOLO inference resolution, e.g. `320`, `480`, or `640` (default: `480`, matching the OpenVINO export's `480x480` input shape).
- `--cooldown`: Auto-cooldown duration in seconds (default: `10.0`).
- Press **`q`** in the preview window to quit.

### 2. Run State Machine & Model Unit Tests
```bash
python -m unittest tests/test_fsm.py -v
```
This verifies 3-of-5 confirmation, 1–2 frame flicker rejection, non-target rejection (`person`, `cow`, `dog`), 10 s cooldown completion, cooldown cancellation on elephant re-entry, `alert_seq` increments, OpenVINO auto-selection, and the Flask JSON contract.

### 3. Tuning Detection & Hysteresis Parameters
- **`elephant_conf`** (`ElephantDetector(..., elephant_conf=0.45)`): Minimum confidence for COCO class `20` (`elephant`). Raise to `0.55–0.60` if distant dark shapes cause false positives; lower slightly (`0.35–0.40`) if occluded elephants are missed. Non-targets use `non_target_conf=0.40`.
- **`imgsz`** (`ElephantDetector(..., imgsz=480)`): Inference size in pixels. The bundled `yolo26n_openvino_model/` is exported at `480x480`; if using a `.pt` model, `320` reduces CPU load further while `640` improves small/distant detections.
- **`window_size` & `confirm_hits`** (`FenceStateMachine(window_size=5, confirm_hits=3)`): Controls the 3-of-5 sliding-window trigger sensitivity. Increasing `confirm_hits` (e.g., `4` of `5`) reduces false triggers at the cost of a slightly slower initial reaction.
- **`cooldown_s`** (`FenceStateMachine(cooldown_s=10.0)`): Seconds the fence remains energized in `COOLDOWN` after the last elephant detection before returning to `MONITORING` (use `reset_to_monitoring()` to clear immediately).
