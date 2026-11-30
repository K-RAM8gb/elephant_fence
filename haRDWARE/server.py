import os
import threading
import time
from datetime import datetime

import cv2
import numpy as np
from flask import Flask, request, jsonify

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
auto_mode = False

hog = cv2.HOGDescriptor()
hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())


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
            print("Motion event started")
            buzzer_cmd = False
        last_frame_time = now
        latest_frame = img
        new_frame = True
        cmd = buzzer_cmd

    return jsonify(buzzer=cmd)


def run_server():
    app.run(host="0.0.0.0", port=5000, threaded=True, debug=False)


def detect_person(img):
    small = cv2.resize(img, (320, int(img.shape[0] * 320 / img.shape[1])))
    rects, _ = hog.detectMultiScale(small, winStride=(8, 8), padding=(8, 8), scale=1.05)
    scale = img.shape[1] / 320
    return [(int(x * scale), int(y * scale), int(w * scale), int(h * scale))
            for (x, y, w, h) in rects]


def main():
    global buzzer_cmd, auto_mode, new_frame

    if RECORD:
        os.makedirs(REC_DIR, exist_ok=True)

    threading.Thread(target=run_server, daemon=True).start()
    print("Server running on port 5000. Keys: b=buzzer on, n=buzzer off, a=auto mode, q=quit")

    blank = np.zeros((480, 640, 3), np.uint8)
    cv2.putText(blank, "Waiting for motion...", (140, 240),
                cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 255), 2)

    shown = blank
    writer = None

    while True:
        with lock:
            img = latest_frame.copy() if (latest_frame is not None and new_frame) else None
            if img is not None:
                new_frame = False
            idle = (time.time() - last_frame_time) > EVENT_GAP

        if img is not None:
            # Save the clean frame before drawing anything on it
            if RECORD:
                if writer is None:
                    name = datetime.now().strftime("%Y%m%d_%H%M%S") + ".mp4"
                    path = os.path.join(REC_DIR, name)
                    h, w = img.shape[:2]
                    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), REC_FPS, (w, h))
                    print("Recording to", path)
                writer.write(img)

            if auto_mode:
                boxes = detect_person(img)
                for (x, y, w, h) in boxes:
                    cv2.rectangle(img, (x, y), (x + w, y + h), (0, 255, 0), 2)
                with lock:
                    buzzer_cmd = len(boxes) > 0
            shown = img
        elif idle:
            shown = blank
            if writer is not None:
                writer.release()
                writer = None
                print("Recording saved")

        display = shown.copy()
        status = f"BUZZER: {'ON' if buzzer_cmd else 'OFF'} | AUTO: {'ON' if auto_mode else 'OFF'}"
        color = (0, 0, 255) if buzzer_cmd else (0, 255, 0)
        cv2.putText(display, status, (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2)
        cv2.imshow("ESP32-S3 Camera", display)

        key = cv2.waitKey(30) & 0xFF
        if key == ord("q"):
            break
        elif key == ord("b"):
            with lock:
                buzzer_cmd = True
        elif key == ord("n"):
            with lock:
                buzzer_cmd = False
        elif key == ord("a"):
            auto_mode = not auto_mode

    if writer is not None:
        writer.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()