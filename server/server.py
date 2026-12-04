import argparse
from collections import deque
from datetime import datetime
import logging
import os
from pathlib import Path
import socket
import sys
import threading
import time

import cv2
import numpy as np
from flask import Flask, jsonify, request
from werkzeug.serving import WSGIRequestHandler

# Locate project root and import AI components
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ai import DecisionOutput, ElephantDetector, FenceState, FenceStateMachine, FrameResult

# Keep HTTP/1.1 persistent connections open so the ESP32 reuses its TCP socket
WSGIRequestHandler.protocol_version = "HTTP/1.1"
logging.getLogger("werkzeug").setLevel(logging.WARNING)

# ---------- SETTINGS ----------
RECORD = True                    # Save event-only video clips when fence is LIVE/COOLDOWN
REC_DIR = str(PROJECT_ROOT / "recordings")
REC_FPS = 10                     # Playback frame rate for saved 5-second clips
VIDEO_DURATION = 5.0             # Length of each recorded video clip in seconds
PRE_EVENT_BUFFER_S = 2.0         # Seconds of pre-event frames buffered before LIVE
MIN_MONITOR_INTERVAL_S = 0.28    # ~3.5 FPS throttling in idle MONITORING to save thermals
STREAM_IDLE_TIMEOUT_S = 5.0      # Tick FSM when no ESP32 frame arrives for >5s

app = Flask(__name__)

lock = threading.Lock()
fsm_lock = threading.Lock()

latest_frame = None
new_frame = False
last_frame_time = 0.0
total_frames_received = 0

fence_cmd = False
current_state = FenceState.MONITORING.value
current_alert_seq = 0
auto_mode = True                 # Elephant AI auto-mode enabled by default

# Initialize AI detector (auto-prefers OpenVINO export when available) and 3-state FSM
print("Initializing Elephant AI detector and 3-state FSM...")
detector = ElephantDetector(elephant_conf=0.45)
fsm = FenceStateMachine(cooldown_s=10.0)


def get_local_ip() -> str:
    """Detect the machine's primary local network IP address."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


@app.route("/health", methods=["GET"])
def health():
    with lock:
        return jsonify(
            status="ok",
            fence=fence_cmd,
            state=current_state,
            alert_seq=current_alert_seq,
            total_frames=total_frames_received,
            auto_mode=auto_mode,
        )


@app.route("/frame", methods=["POST"])
def frame():
    global latest_frame, new_frame, last_frame_time, total_frames_received

    data = np.frombuffer(request.get_data(), np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        with lock:
            return jsonify(fence=fence_cmd, state=current_state, alert_seq=current_alert_seq), 400

    now = time.time()
    with lock:
        if last_frame_time == 0.0 or (now - last_frame_time) > STREAM_IDLE_TIMEOUT_S:
            print("\n[STREAM] ESP32 camera stream connected.")
        last_frame_time = now
        latest_frame = img
        new_frame = True
        total_frames_received += 1
        cmd = fence_cmd
        state_val = current_state
        seq_val = current_alert_seq

    return jsonify(fence=cmd, state=state_val, alert_seq=seq_val)


def run_server() -> None:
    app.run(host="0.0.0.0", port=5000, threaded=True, debug=False)


class VideoClipRecorder:
    """Records event camera frames into standard 5-second MP4 video files."""

    def __init__(self, rec_dir: str, clip_duration: float = 5.0, fps: int = 10):
        self.rec_dir = rec_dir
        self.clip_duration = clip_duration
        self.fps = fps
        self.clip_frames: list[tuple[float, np.ndarray]] = []
        self.clip_start_time: float | None = None
        self.active_filename: str | None = None
        os.makedirs(self.rec_dir, exist_ok=True)

    @property
    def is_recording(self) -> bool:
        return self.clip_start_time is not None

    def get_status_text(self) -> str:
        """Returns formatted status for HUD overlays."""
        if not self.is_recording:
            return ""
        elapsed = min(self.clip_duration, time.time() - self.clip_start_time)
        return f"REC [5s]: {elapsed:.1f}s / {self.clip_duration:.1f}s ({len(self.clip_frames)} frames)"

    def add_frame(self, frame: np.ndarray, timestamp: float | None = None) -> None:
        """Buffers an incoming frame and rolls over to a new clip every clip_duration seconds."""
        now = timestamp if timestamp is not None else time.time()
        if self.clip_start_time is None:
            self.clip_start_time = now
            self.active_filename = datetime.now().strftime("%Y%m%d_%H%M%S") + ".mp4"
            print(f"[REC] Started 5-second event recording: {self.active_filename}")

        self.clip_frames.append((now, frame))

        # Once clip_duration seconds of stream have elapsed, finalize and roll over
        if (now - self.clip_start_time) >= self.clip_duration:
            self.save_clip()
            self.clip_start_time = now
            self.active_filename = datetime.now().strftime("%Y%m%d_%H%M%S") + ".mp4"
            self.clip_frames = [(now, frame)]
            print(f"[REC] Rolled over to next 5-second clip: {self.active_filename}")

    def finalize(self) -> None:
        """Finalizes and saves the active clip when an event or stream ends."""
        if self.clip_frames:
            self.save_clip()
        self.clip_start_time = None
        self.active_filename = None

    def save_clip(self) -> None:
        """Interpolates/paces raw frames so the output MP4 plays for exactly clip_duration seconds."""
        if not self.clip_frames or not self.active_filename:
            return

        path = os.path.join(self.rec_dir, self.active_filename)
        first_frame = self.clip_frames[0][1]
        h, w = first_frame.shape[:2]

        total_output_frames = int(self.fps * self.clip_duration)
        start_t = self.clip_frames[0][0]

        writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), self.fps, (w, h))

        idx = 0
        for tick in range(total_output_frames):
            tick_t = start_t + (tick / self.fps)
            while idx + 1 < len(self.clip_frames) and self.clip_frames[idx + 1][0] <= tick_t:
                idx += 1
            writer.write(self.clip_frames[idx][1])

        writer.release()
        frame_count = len(self.clip_frames)
        print(
            f"[REC] Saved 5-second video to {path} "
            f"({frame_count} stream frames paced to {total_output_frames} frames at {self.fps} FPS)"
        )
        self.clip_frames.clear()


def render_standby_dashboard(
    local_ip: str,
    total_frames: int,
    state_str: str,
    fence_live: bool,
    alert_seq: int,
) -> np.ndarray:
    """Renders an informative monitoring screen when waiting for ESP32 frames."""
    canvas = np.zeros((480, 640, 3), dtype=np.uint8)

    # Top title bar
    cv2.rectangle(canvas, (0, 0), (640, 48), (35, 35, 35), -1)
    cv2.putText(
        canvas,
        "SMART ELEPHANT FENCE - EDGE SERVER (ALWAYS-ON)",
        (15, 32),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.58,
        (0, 220, 255),
        2,
    )

    # Status box
    box_border = (0, 0, 255) if fence_live else (0, 140, 255)
    cv2.rectangle(canvas, (20, 68), (620, 168), (45, 25, 20), -1)
    cv2.rectangle(canvas, (20, 68), (620, 168), box_border, 1)
    cv2.putText(
        canvas,
        f"STATE: {state_str} | FENCE: {'LIVE' if fence_live else 'SAFE'} | SEQ: {alert_seq}",
        (35, 102),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.58,
        (255, 255, 255),
        2,
    )
    cv2.putText(
        canvas,
        f"Endpoint: http://{local_ip}:5000/frame (Waiting for stream)",
        (35, 136),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.52,
        (0, 255, 120),
        2,
    )

    # Guidance details
    y = 198
    line_h = 28
    hints = [
        f"- ESP32 frames received: {total_frames}",
        "- Adaptive YOLO26n: ~3.5 FPS monitoring, full speed on detection",
        "- Event-only recording: clips saved to recordings/ when LIVE",
        "- Ensure API_ENDPOINT in passwords.h matches the URL above",
    ]
    for hint in hints:
        cv2.putText(canvas, hint, (25, y), cv2.FONT_HERSHEY_SIMPLEX, 0.47, (200, 200, 200), 1)
        y += line_h

    # Quick test prompt box
    y += 10
    cv2.rectangle(canvas, (20, y), (620, y + 60), (25, 45, 25), -1)
    cv2.rectangle(canvas, (20, y), (620, y + 60), (0, 200, 0), 1)
    cv2.putText(
        canvas,
        "NO ESP32 CONNECTED RIGHT NOW?",
        (35, y + 25),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.52,
        (100, 255, 100),
        2,
    )
    cv2.putText(
        canvas,
        "Press [W] to test using your PC webcam!",
        (35, y + 48),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        (255, 255, 255),
        2,
    )

    # Footer controls
    cv2.rectangle(canvas, (0, 445), (640, 480), (30, 30, 30), -1)
    footer = "Keys: [W] Webcam | [A] AI Auto | [B] Fence ON | [N] Fence OFF | [Q] Quit"
    cv2.putText(canvas, footer, (15, 468), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (180, 180, 180), 1)

    return canvas


def _trim_pre_event_buffer(
    buf: deque[tuple[float, np.ndarray]],
    now_wall: float,
    max_age_s: float = PRE_EVENT_BUFFER_S,
) -> None:
    while buf and (now_wall - buf[0][0]) > max_age_s:
        buf.popleft()


def main() -> None:
    global fence_cmd, current_state, current_alert_seq, auto_mode, new_frame

    parser = argparse.ArgumentParser(description="Elephant Fence Always-On Edge Server")
    parser.add_argument("--webcam", action="store_true", help="Start directly with local webcam simulation")
    args, _ = parser.parse_known_args()

    if RECORD:
        os.makedirs(REC_DIR, exist_ok=True)

    local_ip = get_local_ip()

    threading.Thread(target=run_server, daemon=True).start()
    print("=" * 65)
    print("  SMART ELEPHANT FENCE - ALWAYS-ON EDGE SERVER")
    print(f"  Listening on: http://{local_ip}:5000/frame")
    print("=" * 65)
    print("Controls:")
    print("  w : Toggle Local PC Webcam Simulation Mode")
    print("  a : Toggle Elephant AI Auto-Mode (ON by default)")
    print("  b : Force Fence ON (pauses AI Auto-Mode)")
    print("  n : Force Fence OFF (pauses AI Auto-Mode)")
    print("  q : Quit Server")
    print("=" * 65)

    webcam_mode = args.webcam
    webcam_cap = None
    if webcam_mode:
        webcam_cap = cv2.VideoCapture(0)
        print("[INFO] Started in Webcam Simulation Mode.")

    recorder = VideoClipRecorder(rec_dir=REC_DIR, clip_duration=VIDEO_DURATION, fps=REC_FPS) if RECORD else None
    pre_event_buffer: deque[tuple[float, np.ndarray]] = deque(maxlen=60)

    last_inference_ts = 0.0
    last_result = FrameResult([], False, 0.0, [], 0.0)
    last_decision = DecisionOutput(
        state=FenceState.MONITORING,
        fence_live=False,
        alert_seq=0,
    )
    prev_fence_live = False

    shown = render_standby_dashboard(local_ip, 0, current_state, fence_cmd, current_alert_seq)

    while True:
        now_wall = time.time()
        now_mono = time.monotonic()

        with lock:
            img = latest_frame.copy() if (latest_frame is not None and new_frame) else None
            if img is not None:
                new_frame = False
            stream_idle = last_frame_time == 0.0 or (now_wall - last_frame_time) > STREAM_IDLE_TIMEOUT_S
            frame_count = total_frames_received
            live_cmd = fence_cmd
            state_snapshot = current_state
            seq_snapshot = current_alert_seq

        # Webcam simulation fallback when no live ESP32 stream is arriving
        is_simulated = False
        if img is None and webcam_mode and stream_idle:
            if webcam_cap is not None and webcam_cap.isOpened():
                ret, sim_frame = webcam_cap.read()
                if ret:
                    img = sim_frame
                    is_simulated = True

        if img is not None:
            if auto_mode:
                with fsm_lock:
                    should_throttle = (
                        fsm.state == FenceState.MONITORING and sum(fsm._window) == 0
                    )

                if not should_throttle or (now_mono - last_inference_ts) >= MIN_MONITOR_INTERVAL_S:
                    result = detector.detect(img)
                    last_inference_ts = time.monotonic()
                    with fsm_lock:
                        decision = fsm.update(frame_result=result)
                    last_result = result
                    last_decision = decision

                    if decision.event_log:
                        print(f"[AI EVENT] {decision.event_log} (alert_seq={decision.alert_seq})")

                    with lock:
                        fence_cmd = decision.fence_live
                        current_state = decision.state.value
                        current_alert_seq = decision.alert_seq
                else:
                    # Throttled frame in idle MONITORING: reuse last decision without burning CPU
                    result = FrameResult([], False, 0.0, [], last_result.inference_ms)
                    decision = last_decision

                # Event-only video recording (with 2s pre-event buffer flush on LIVE entry)
                if recorder is not None and not is_simulated:
                    if decision.fence_live:
                        if not prev_fence_live and pre_event_buffer:
                            _trim_pre_event_buffer(pre_event_buffer, now_wall)
                            for buf_ts, buf_frame in pre_event_buffer:
                                recorder.add_frame(buf_frame, timestamp=buf_ts)
                            pre_event_buffer.clear()
                        recorder.add_frame(img, timestamp=now_wall)
                    else:
                        if recorder.is_recording:
                            recorder.finalize()
                        pre_event_buffer.append((now_wall, img))
                        _trim_pre_event_buffer(pre_event_buffer, now_wall)

                prev_fence_live = decision.fence_live
                shown = detector.draw_overlay(img, result, decision, window_size=fsm.window_size)
            else:
                manual_display = img.copy()
                status = f"MANUAL MODE | FENCE: {'ON' if live_cmd else 'OFF'} | SEQ: {seq_snapshot}"
                color = (0, 0, 255) if live_cmd else (0, 255, 0)
                cv2.putText(
                    manual_display,
                    status,
                    (10, 30),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.65,
                    color,
                    2,
                )
                shown = manual_display
                if recorder is not None and not is_simulated:
                    if live_cmd:
                        recorder.add_frame(img, timestamp=now_wall)
                    elif recorder.is_recording:
                        recorder.finalize()

            # Recording indicator badge in top-right corner
            if recorder is not None and recorder.is_recording and not is_simulated:
                rec_txt = recorder.get_status_text()
                (tw, _), _ = cv2.getTextSize(rec_txt, cv2.FONT_HERSHEY_SIMPLEX, 0.48, 1)
                cv2.rectangle(shown, (shown.shape[1] - tw - 25, 10), (shown.shape[1] - 10, 36), (0, 0, 180), -1)
                cv2.circle(shown, (shown.shape[1] - tw - 15, 23), 5, (0, 0, 255), -1)
                cv2.putText(
                    shown,
                    rec_txt,
                    (shown.shape[1] - tw - 5, 27),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.48,
                    (255, 255, 255),
                    1,
                )

            # Webcam simulation banner at bottom
            if is_simulated:
                cv2.rectangle(shown, (0, shown.shape[0] - 28), (shown.shape[1], shown.shape[0]), (0, 80, 180), -1)
                cv2.putText(
                    shown,
                    "WEBCAM SIMULATION (Press 'w' to exit back to ESP32 monitoring)",
                    (10, shown.shape[0] - 8),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.5,
                    (255, 255, 255),
                    1,
                )

        elif stream_idle:
            # No ESP32 frame for >5s: tick FSM so LIVE/COOLDOWN expires cleanly
            if auto_mode:
                with fsm_lock:
                    decision = fsm.update(frame_result=None)
                last_decision = decision
                if decision.event_log:
                    print(f"[AI EVENT] {decision.event_log} (alert_seq={decision.alert_seq})")
                with lock:
                    fence_cmd = decision.fence_live
                    current_state = decision.state.value
                    current_alert_seq = decision.alert_seq
                    live_cmd = fence_cmd
                    state_snapshot = current_state
                    seq_snapshot = current_alert_seq
                prev_fence_live = decision.fence_live

            if recorder is not None and recorder.is_recording:
                recorder.finalize()
            pre_event_buffer.clear()

            shown = render_standby_dashboard(local_ip, frame_count, state_snapshot, live_cmd, seq_snapshot)
            time.sleep(0.02)
        else:
            # Brief pause (<5s) between ESP32 frames: keep displaying last frame
            time.sleep(0.005)

        cv2.imshow("ESP32-S3 Camera - Smart Elephant Fence", shown)

        key = cv2.waitKey(1) & 0xFF
        if key == ord("q"):
            print("Shutting down server...")
            break
        elif key == ord("w"):
            webcam_mode = not webcam_mode
            if webcam_mode:
                if webcam_cap is None or not webcam_cap.isOpened():
                    webcam_cap = cv2.VideoCapture(0)
                print("[MODE] Webcam Simulation: ENABLED")
            else:
                if webcam_cap is not None:
                    webcam_cap.release()
                    webcam_cap = None
                print("[MODE] Webcam Simulation: DISABLED (Waiting for ESP32)")
        elif key == ord("b"):
            auto_mode = False
            with lock:
                if not fence_cmd:
                    current_alert_seq += 1
                fence_cmd = True
                current_state = FenceState.LIVE.value
            print("[MANUAL] Fence forced ON (AI Auto-Mode paused; press [A] to resume)")
        elif key == ord("n"):
            auto_mode = False
            with fsm_lock:
                fsm.reset_to_monitoring()
            with lock:
                if fence_cmd:
                    current_alert_seq += 1
                fence_cmd = False
                current_state = FenceState.MONITORING.value
            print("[MANUAL] Fence forced OFF (AI Auto-Mode paused; press [A] to resume)")
        elif key == ord("a"):
            auto_mode = not auto_mode
            print(f"[MODE] Elephant AI Auto-Mode: {'ENABLED' if auto_mode else 'DISABLED'}")

    if webcam_cap is not None:
        webcam_cap.release()
    if recorder is not None:
        recorder.finalize()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
