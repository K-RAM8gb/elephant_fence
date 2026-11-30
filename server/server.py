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
REC_FPS = 8                # approximate frame rate of the incoming stream
EVENT_GAP = 3.0            # seconds without frames = event ended

app = Flask(__name__)

lock = threading.Lock()
latest_frame = None
new_frame = False
last_frame_time = 0.0
total_frames_received = 0

buzzer_cmd = False
auto_mode = True           # Elephant AI auto-mode enabled by default

# Initialize AI detector and state machine (uses bundled yolo26n.pt by default)
print("Initializing Elephant AI detector and state machine...")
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


@app.route("/frame", methods=["POST"])
def frame():
    global latest_frame, new_frame, last_frame_time, buzzer_cmd, total_frames_received

    data = np.frombuffer(request.get_data(), np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        return jsonify(buzzer=False), 400

    now = time.time()
    with lock:
        # A gap in frames means this is a new motion event
        if now - last_frame_time > EVENT_GAP:
            print(f"\n[EVENT] Motion event started! Incoming ESP32 stream...")
            buzzer_cmd = False
        last_frame_time = now
        latest_frame = img
        new_frame = True
        total_frames_received += 1
        cmd = buzzer_cmd

    return jsonify(buzzer=cmd)


def run_server():
    app.run(host="0.0.0.0", port=5000, threaded=True, debug=False)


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
        "• ESP32 only streams when the PIR sensor detects motion",
        "• Verify ESP32 is powered and connected to the same Wi-Fi",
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

    writer = None

    while True:
        with lock:
            img = latest_frame.copy() if (latest_frame is not None and new_frame) else None
            if img is not None:
                new_frame = False
            idle = (time.time() - last_frame_time) > EVENT_GAP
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
            # 1. Record clean raw frame before overlaying graphics (only for real ESP32 events)
            if RECORD and not is_simulated:
                if writer is None:
                    name = datetime.now().strftime("%Y%m%d_%H%M%S") + ".mp4"
                    path = os.path.join(REC_DIR, name)
                    h, w = img.shape[:2]
                    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), REC_FPS, (w, h))
                    print(f"[REC] Started recording to {path}")
                writer.write(img)

            # 2. Process frame with Elephant AI
            if auto_mode:
                result = detector.detect(img)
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

            # If this is webcam simulation, add an indicator banner at bottom
            if is_simulated:
                cv2.rectangle(shown, (0, shown.shape[0] - 28), (shown.shape[1], shown.shape[0]), (0, 80, 180), -1)
                cv2.putText(shown, "WEBCAM SIMULATION (Press 'w' to exit back to ESP32 standby)",
                            (10, shown.shape[0] - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)

        elif idle:
            # When camera is quiet, update state machine so cooldown timers expire cleanly
            decision = fsm.update(motion_active=False, frame_result=None)
            if decision.event_log:
                print(f"[AI EVENT] {decision.event_log}")
            with lock:
                if auto_mode:
                    buzzer_cmd = decision.fence_live

            shown = render_standby_dashboard(local_ip, frame_count, webcam_mode)
            if writer is not None:
                writer.release()
                writer = None
                print("[REC] Recording saved")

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
    if writer is not None:
        writer.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
