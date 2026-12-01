import argparse
import sys
import time
from pathlib import Path
import cv2

# Ensure project root is in sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ai import ElephantDetector, FenceState, FenceStateMachine, FrameResult


def main() -> None:
    parser = argparse.ArgumentParser(description="Offline Smart-Fence AI Test Harness")
    parser.add_argument("--source", default="0", help="Webcam index (0), video path, or ESP32 MJPEG URL")
    parser.add_argument("--model", default=None, help="Path to .pt or OpenVINO model dir (defaults to bundled yolo26n.pt)")
    parser.add_argument("--conf", type=float, default=0.45, help="Elephant confidence threshold")
    parser.add_argument("--imgsz", type=int, default=480, help="Inference resolution (320, 480, or 640)")
    parser.add_argument("--cooldown", type=float, default=10.0, help="Auto-cooldown seconds")
    parser.add_argument("--always-awake", action="store_true", help="Bypass simulated PIR standby")
    args = parser.parse_args()

    source = int(args.source) if args.source.isdigit() else args.source
    cap = cv2.VideoCapture(source)
    if not cap.isOpened():
        raise RuntimeError(f"Could not open video source: {args.source}")

    detector = ElephantDetector(model_path=args.model, elephant_conf=args.conf, imgsz=args.imgsz)
    fsm = FenceStateMachine(cooldown_s=args.cooldown)

    sim_pir_until = 0.0
    print("[INFO] Press 'm' to simulate PIR motion (5s pulse), 'q' to quit.")

    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break

            now = time.monotonic()
            motion_active = args.always_awake or (now < sim_pir_until)

            # Only run YOLO when woken by PIR (or already LIVE/COOLDOWN)
            if fsm.state == FenceState.STANDBY and not motion_active:
                empty_result = FrameResult([], False, 0.0, [], 0.0)
                decision = fsm.update(motion_active=False, frame_result=None, now=now)
                display = detector.draw_overlay(frame, empty_result, decision)
            else:
                result = detector.detect(frame)
                decision = fsm.update(motion_active=motion_active, frame_result=result, now=now)
                display = detector.draw_overlay(frame, result, decision)

            if decision.event_log:
                print(f"[EVENT] {decision.event_log}")
            if decision.command in ("ON", "OFF"):
                print(f"[RELAY CMD] -> /fence?state={decision.command.lower()}")

            cv2.imshow("Smart-Trigger Fence AI (Offline Test)", display)
            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                break
            if key == ord("m"):
                sim_pir_until = time.monotonic() + 5.0
                print("[SIM] PIR motion pulse triggered (5s)")
    finally:
        cap.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()