import argparse
import sys
import time
from pathlib import Path

import cv2

# Ensure project root is in sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ai import DecisionOutput, ElephantDetector, FenceState, FenceStateMachine, FrameResult

MIN_MONITOR_INTERVAL_S = 0.28  # ~3.5 FPS adaptive throttle while idle in MONITORING


def main() -> None:
    parser = argparse.ArgumentParser(description="Offline Always-On Elephant Fence AI Test Harness")
    parser.add_argument("--source", default="0", help="Webcam index (0) or video file path")
    parser.add_argument("--model", default=None, help="Path to OpenVINO model dir or .pt (auto-prefers OpenVINO)")
    parser.add_argument("--conf", type=float, default=0.45, help="Elephant confidence threshold")
    parser.add_argument("--imgsz", type=int, default=480, help="Inference resolution (320, 480, or 640)")
    parser.add_argument("--cooldown", type=float, default=10.0, help="Auto-cooldown seconds")
    args = parser.parse_args()

    source = int(args.source) if args.source.isdigit() else args.source
    cap = cv2.VideoCapture(source)
    if not cap.isOpened():
        raise RuntimeError(f"Could not open video source: {args.source}")

    detector = ElephantDetector(model_path=args.model, elephant_conf=args.conf, imgsz=args.imgsz)
    fsm = FenceStateMachine(cooldown_s=args.cooldown)

    last_inference_ts = 0.0
    last_result = FrameResult([], False, 0.0, [], 0.0)
    last_decision = DecisionOutput(state=FenceState.MONITORING, fence_live=False, alert_seq=0)

    print("[INFO] Always-on vision active (MONITORING -> LIVE -> COOLDOWN). Press 'q' to quit.")

    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break

            now = time.monotonic()
            should_throttle = fsm.state == FenceState.MONITORING and sum(fsm._window) == 0

            if not should_throttle or (now - last_inference_ts) >= MIN_MONITOR_INTERVAL_S:
                result = detector.detect(frame)
                last_inference_ts = now
                decision = fsm.update(frame_result=result, now=now)
                last_result = result
                last_decision = decision

                if decision.event_log:
                    print(f"[EVENT] {decision.event_log} (alert_seq={decision.alert_seq})")
                if decision.command in ("ON", "OFF"):
                    print(f"[FENCE CMD] -> fence={decision.fence_live} (alert_seq={decision.alert_seq})")
            else:
                result = FrameResult([], False, 0.0, [], last_result.inference_ms)
                decision = last_decision

            display = detector.draw_overlay(frame, result, decision, window_size=fsm.window_size)
            cv2.imshow("Always-On Elephant Fence AI (Offline Test)", display)
            if (cv2.waitKey(1) & 0xFF) == ord("q"):
                break
    finally:
        cap.release()
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
