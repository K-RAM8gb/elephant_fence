import argparse
import os
import socket
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from flask import Flask, request, jsonify

# Locate project root and import AI components
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ai import ElephantDetector, FenceStateMachine, FenceState, FrameResult

# ---------- SETTINGS ----------
RECORD = True              # save each motion event as a video file
REC_DIR = str(PROJECT_ROOT / "recordings")
REC_FPS = 10               # playback frame rate for saved 5-second videos
VIDEO_DURATION = 5.0       # length of each recorded video clip in seconds (5-second videos)
EVENT_GAP = 2.0            # seconds without frames = event ended

app = Flask(__name__)

lock = threading.Lock()
fsm_lock = threading.Lock()
latest_frame = None
new_frame = False
last_frame_time = 0.0
total_frames_received = 0
sleep_requested = False

buzzer_cmd = False
auto_mode = True           # Elephant AI auto-mode enabled by default

# Initialize AI detector and state machine (uses bundled yolo26n.pt by default)
print("Initializing Elephant AI detector and state machine...")
detector = ElephantDetector(elephant_conf=0.45)
fsm = FenceStateMachine(cooldown_s=10.0, verify_timeout_s=2.0)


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
    with fsm_lock:
        state_val = fsm.state.value
    with lock:
        return jsonify(
            status="ok",
            state=state_val,
            buzzer=buzzer_cmd,
            total_frames=total_frames_received,
        )


@app.route("/sleep", methods=["POST"])
def sleep_notify():
    """Called by ESP32 when its 5-second motion scan finishes without triggering."""
    global buzzer_cmd, sleep_requested

    # Allow the main loop a brief moment to finish inference on the final queued frame
    deadline = time.time() + 0.3
    while time.time() < deadline:
        with lock:
            if not new_frame:
                break
        time.sleep(0.02)

    with fsm_lock:
        if auto_mode and fsm.state == FenceState.VERIFYING:
            fsm.reset_to_standby()
            with lock:
                buzzer_cmd = False
            print("[AI EVENT] 5s scan complete (no elephant) -> AI sleeping (STANDBY)")
        state_val = fsm.state.value

    with lock:
        sleep_requested = True
        cmd = buzzer_cmd

    return jsonify(status="sleeping" if not cmd else "active", state=state_val, buzzer=cmd)


@app.route("/frame", methods=["POST"])
def frame():
    global latest_frame, new_frame, last_frame_time, buzzer_cmd, total_frames_received, sleep_requested

    data = np.frombuffer(request.get_data(), np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        return jsonify(buzzer=False), 400

    now = time.time()
    with fsm_lock:
        state_val = fsm.state.value
    with lock:
        # A gap in frames means this is a new motion event
        if now - last_frame_time > EVENT_GAP:
            print("\n[EVENT] Motion event started! Incoming ESP32 stream...")
            if auto_mode and state_val == FenceState.STANDBY.value:
                buzzer_cmd = False
        last_frame_time = now
        latest_frame = img
        new_frame = True
        sleep_requested = False
        total_frames_received += 1
        cmd = buzzer_cmd

    return jsonify(buzzer=cmd, state=state_val)


def run_server():
    app.run(host="0.0.0.0", port=5000, threaded=True, debug=False)


class VideoClipRecorder:
    """Records incoming ESP32 camera frames into standard 5-second video files."""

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
        """Buffers an incoming frame and rolls over to a new clip every 5 seconds."""
        now = timestamp if timestamp is not None else time.time()
        if self.clip_start_time is None:
            self.clip_start_time = now
            self.active_filename = datetime.now().strftime("%Y%m%d_%H%M%S") + ".mp4"
            print(f"[REC] Started 5-second video recording: {self.active_filename}")

        self.clip_frames.append((now, frame))

        # Once 5.0 seconds of stream have elapsed, finalize and roll over to the next 5s clip
        if (now - self.clip_start_time) >= self.clip_duration:
            self.save_clip()
            self.clip_start_time = now
            self.active_filename = datetime.now().strftime("%Y%m%d_%H%M%S") + ".mp4"
            self.clip_frames = [(now, frame)]
            print(f"[REC] Rolled over to next 5-second video: {self.active_filename}")

    def finalize(self) -> None:
        """Finalizes and saves the active 5-second video when stream becomes idle."""
        if self.clip_frames:
            self.save_clip()
            self.clip_start_time = None
            self.active_filename = None

    def save_clip(self) -> None:
        """Interpolates/paces raw frames so the output MP4 plays for exactly 5.0 seconds."""
        if not self.clip_frames or not self.active_filename:
            return

        path = os.path.join(self.rec_dir, self.active_filename)
        first_frame = self.clip_frames[0][1]
        h, w = first_frame.shape[:2]

        total_output_frames = int(self.fps * self.clip_duration)  # e.g. 10 * 5.0 = 50 frames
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
        print(f"[REC] Saved 5-second video to {path} ({frame_count} stream frames paced to {total_output_frames} frames at {self.fps} FPS, duration: {self.clip_duration:.1f}s)")
        self.clip_frames.clear()


def render_standby_dashboard(local_ip: str, total_frames: int, webcam_active: bool) -> np.ndarray:
    """Renders an informative standby screen instead of a plain black frame."""
    canvas = np.zeros((480, 640, 3), dtype=np.uint8)

    # Top title bar
    cv2.rectangle(canvas, (0, 0), (640, 48), (35, 35, 35), -1)
    cv2.putText(canvas, "SMART ELEPHANT FENCE - EDGE SERVER", (15, 32),
                cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 220, 255), 2)

    # Status box
    cv2.rectangle(canvas, (20, 70), (620, 160), (45, 25, 20), -1)
    cv2.rectangle(canvas, (20, 70), (620, 160), (0, 140, 255), 1)
    cv2.putText(canvas, "STATUS: STANDBY (Waiting for ESP32 stream)", (35, 105),
                cv2.FONT_HERSHEY_SIMPLEX, 0.62, (255, 255, 255), 2)
    cv2.putText(canvas, f"Server URL: http://{local_ip}:5000/frame", (35, 138),
                cv2.FONT_HERSHEY_SIMPLEX, 0.58, (0, 255, 120), 2)

    # Guidance details
    y = 195
    line_h = 28
    hints = [
        f"• ESP32 frames received so far: {total_frames}",
        "• Video recording: 5-second video clips saved to recordings/",
        "• ESP32 streams 5-second video upon motion (or continuous test)",
        "• Check that SERVER_URL in esp32_cam.ino matches the IP above",
    ]
    for hint in hints:
        cv2.putText(canvas, hint, (25, y), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (200, 200, 200), 1)
        y += line_h

    # Quick test prompt box
    y += 10
    cv2.rectangle(canvas, (20, y), (620, y + 60), (25, 45, 25), -1)
    cv2.rectangle(canvas, (20, y), (620, y + 60), (0, 200, 0), 1)
    cv2.putText(canvas, "NO ESP32 CONNECTED RIGHT NOW?", (35, y + 25),
                cv2.FONT_HERSHEY_SIMPLEX, 0.52, (100, 255, 100), 2)
    cv2.putText(canvas, "Press [W] to test using your PC webcam!", (35, y + 48),
                cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2)

    # Footer controls
    cv2.rectangle(canvas, (0, 445), (640, 480), (30, 30, 30), -1)
    footer = "Keys: [W] Webcam Test | [A] AI Auto-Mode | [B/N] Relay ON/OFF | [Q] Quit"
    cv2.putText(canvas, footer, (15, 468), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (180, 180, 180), 1)

    return canvas


def main():
    global buzzer_cmd, auto_mode, new_frame

    parser = argparse.ArgumentParser(description="Elephant Fence Backend Edge Server")
    parser.add_argument("--webcam", action="store_true", help="Start directly with local webcam simulation")
    args, _ = parser.parse_known_args()

    if RECORD:
        os.makedirs(REC_DIR, exist_ok=True)

    local_ip = get_local_ip()

    threading.Thread(target=run_server, daemon=True).start()
    print("=" * 65)
    print("  SMART ELEPHANT FENCE - CENTRAL SERVER")
    print(f"  Listening on: http://{local_ip}:5000/frame")
    print("=" * 65)
    print("Controls:")
    print("  w : Toggle Local PC Webcam Simulation Mode")
    print("  a : Toggle Elephant AI Auto-Mode (ON by default)")
    print("  b : Force Relay/Buzzer ON")
    print("  n : Force Relay/Buzzer OFF")
    print("  q : Quit Server")
    print("=" * 65)

    webcam_mode = args.webcam
    webcam_cap = None
    if webcam_mode:
        webcam_cap = cv2.VideoCapture(0)
        print("[INFO] Started in Webcam Simulation Mode.")

    recorder = VideoClipRecorder(rec_dir=REC_DIR, clip_duration=VIDEO_DURATION, fps=REC_FPS) if RECORD else None
    shown = render_standby_dashboard(local_ip, 0, webcam_mode)

    while True:
        with lock:
            img = latest_frame.copy() if (latest_frame is not None and new_frame) else None
            if img is not None:
                new_frame = False
            idle = sleep_requested or ((time.time() - last_frame_time) > EVENT_GAP)
            frame_count = total_frames_received

        # If in webcam simulation mode and no live ESP32 stream is arriving
        is_simulated = False
        if img is None and webcam_mode and idle:
            if webcam_cap is not None and webcam_cap.isOpened():
                ret, sim_frame = webcam_cap.read()
                if ret:
                    img = sim_frame
                    is_simulated = True

        if img is not None:
            # 1. Record clean raw frame into 5-second video clips (only for real ESP32 events)
            if recorder is not None and not is_simulated:
                recorder.add_frame(img)

            # 2. Process frame with Elephant AI
            if auto_mode:
                result = detector.detect(img)
                with fsm_lock:
                    decision = fsm.update(motion_active=True, frame_result=result)
                if decision.event_log:
                    print(f"[AI EVENT] {decision.event_log}")

                with lock:
                    buzzer_cmd = decision.fence_live

                shown = detector.draw_overlay(img, result, decision)
            else:
                manual_display = img.copy()
                status = f"MANUAL MODE | BUZZER: {'ON' if buzzer_cmd else 'OFF'}"
                color = (0, 0, 255) if buzzer_cmd else (0, 255, 0)
                cv2.putText(manual_display, status, (10, 30),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)
                shown = manual_display

            # If recording, draw 5-second recording indicator badge in top right corner
            if recorder is not None and recorder.is_recording and not is_simulated:
                rec_txt = recorder.get_status_text()
                (tw, th), _ = cv2.getTextSize(rec_txt, cv2.FONT_HERSHEY_SIMPLEX, 0.48, 1)
                cv2.rectangle(shown, (shown.shape[1] - tw - 25, 10), (shown.shape[1] - 10, 36), (0, 0, 180), -1)
                cv2.circle(shown, (shown.shape[1] - tw - 15, 23), 5, (0, 0, 255), -1)
                cv2.putText(shown, rec_txt, (shown.shape[1] - tw - 5, 27),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.48, (255, 255, 255), 1)

            # If this is webcam simulation, add an indicator banner at bottom
            if is_simulated:
                cv2.rectangle(shown, (0, shown.shape[0] - 28), (shown.shape[1], shown.shape[0]), (0, 80, 180), -1)
                cv2.putText(shown, "WEBCAM SIMULATION (Press 'w' to exit back to ESP32 standby)",
                            (10, shown.shape[0] - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)

        elif idle:
            # When camera is quiet, update state machine so cooldown timers expire cleanly
            with fsm_lock:
                decision = fsm.update(motion_active=False, frame_result=None)
            if decision.event_log:
                print(f"[AI EVENT] {decision.event_log}")
            with lock:
                if auto_mode:
                    buzzer_cmd = decision.fence_live

            shown = render_standby_dashboard(local_ip, frame_count, webcam_mode)
            if recorder is not None and recorder.is_recording:
                recorder.finalize()

        display = shown.copy()
        cv2.imshow("ESP32-S3 Camera - Smart Elephant Fence", display)

        key = cv2.waitKey(30) & 0xFF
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
            with lock:
                buzzer_cmd = True
            print("[MANUAL] Buzzer forced ON")
        elif key == ord("n"):
            with lock:
                buzzer_cmd = False
            print("[MANUAL] Buzzer forced OFF")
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
