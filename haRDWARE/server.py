import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from flask import Flask, request, jsonify

# Locate smart-fence-ai directory and import AI components
AI_DIR = Path(__file__).resolve().parent.parent / "smart-fence-ai"
if str(AI_DIR) not in sys.path:
    sys.path.insert(0, str(AI_DIR))

from ai_engine import ElephantDetector, FenceStateMachine, FenceState, FrameResult

# ---------- SETTINGS ----------
RECORD = True              # save each motion event as a video file
REC_DIR = "recordings"
REC_FPS = 8                # approximate frame rate of the incoming stream
EVENT_GAP = 3.0            # seconds without frames = event ended

app = Flask(__name__)

lock = threading.Lock()
latest_frame = None
new_frame = False
last_frame_time = 0.0

buzzer_cmd = False
auto_mode = True           # Elephant AI auto-mode enabled by default

# Initialize AI detector and state machine
MODEL_PATH = str(AI_DIR / "models" / "yolo26n.pt")
print(f"Loading Elephant AI model from: {MODEL_PATH}")
detector = ElephantDetector(model_path=MODEL_PATH, elephant_conf=0.45)
fsm = FenceStateMachine(cooldown_s=10.0)


@app.route("/frame", methods=["POST"])
def frame():
    global latest_frame, new_frame, last_frame_time, buzzer_cmd

    data = np.frombuffer(request.get_data(), np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        return jsonify(buzzer=False), 400

    now = time.time()
    with lock:
        # A gap in frames means this is a new motion event
        if now - last_frame_time > EVENT_GAP:
            print("Motion event started (PIR triggered ESP32-S3)")
            buzzer_cmd = False
        last_frame_time = now
        latest_frame = img
        new_frame = True
        cmd = buzzer_cmd

    return jsonify(buzzer=cmd)


def run_server():
    app.run(host="0.0.0.0", port=5000, threaded=True, debug=False)


def main():
    global buzzer_cmd, auto_mode, new_frame

    if RECORD:
        os.makedirs(REC_DIR, exist_ok=True)

    threading.Thread(target=run_server, daemon=True).start()
    print("=" * 60)
    print("Server running on port 5000.")
    print("Controls:")
    print("  a : Toggle Elephant AI Auto-Mode")
    print("  b : Manual Buzzer / Relay ON")
    print("  n : Manual Buzzer / Relay OFF")
    print("  q : Quit Server")
    print("=" * 60)

    blank = np.zeros((480, 640, 3), np.uint8)
    cv2.putText(blank, "Waiting for PIR motion...", (120, 240),
                cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)

    shown = blank
    writer = None

    while True:
        with lock:
            img = latest_frame.copy() if (latest_frame is not None and new_frame) else None
            if img is not None:
                new_frame = False
            idle = (time.time() - last_frame_time) > EVENT_GAP

        if img is not None:
            # 1. Record clean raw frame before overlaying graphics
            if RECORD:
                if writer is None:
                    name = datetime.now().strftime("%Y%m%d_%H%M%S") + ".mp4"
                    path = os.path.join(REC_DIR, name)
                    h, w = img.shape[:2]
                    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), REC_FPS, (w, h))
                    print(f"[REC] Started recording to {path}")
                writer.write(img)

            # 2. Process frame with Elephant AI or manual mode
            if auto_mode:
                result = detector.detect(img)
                decision = fsm.update(motion_active=True, frame_result=result)
                if decision.event_log:
                    print(f"[AI EVENT] {decision.event_log}")

                with lock:
                    buzzer_cmd = decision.fence_live

                shown = detector.draw_overlay(img, result, decision)
            else:
                # Manual mode HUD
                manual_display = img.copy()
                status = f"MANUAL MODE | BUZZER: {'ON' if buzzer_cmd else 'OFF'}"
                color = (0, 0, 255) if buzzer_cmd else (0, 255, 0)
                cv2.putText(manual_display, status, (10, 30),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)
                shown = manual_display

        elif idle:
            # When camera is quiet, update state machine so cooldown timers expire cleanly
            decision = fsm.update(motion_active=False, frame_result=None)
            if decision.event_log:
                print(f"[AI EVENT] {decision.event_log}")
            with lock:
                if auto_mode:
                    buzzer_cmd = decision.fence_live

            shown = blank
            if writer is not None:
                writer.release()
                writer = None
                print("[REC] Recording saved")

        display = shown.copy()
        cv2.imshow("ESP32-S3 Camera - Smart Elephant Fence", display)

        key = cv2.waitKey(30) & 0xFF
        if key == ord("q"):
            print("Shutting down...")
            break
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

    if writer is not None:
        writer.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
