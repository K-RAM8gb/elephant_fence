"""
Checkpoint Test Suite for the PC Edge Server & Elephant AI Engine.

Run directly for a human-readable checkpoint report:
    python3 tests/test_checkpoints.py

Or run with unittest:
    python3 -m unittest tests/test_checkpoints.py

Optional live hardware/webcam checks:
    python3 tests/test_checkpoints.py --live-server http://127.0.0.1:5000
    python3 tests/test_checkpoints.py --webcam
"""

import argparse
import sys
import unittest
from pathlib import Path

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ai.ai_engine import (  # noqa: E402
    DEFAULT_MODEL_PATH,
    ELEPHANT_CLASS_ID,
    Detection,
    ElephantDetector,
    FenceState,
    FenceStateMachine,
    FrameResult,
)
from server import server as server_mod  # noqa: E402


def _make_result(elephant: bool, non_targets: list[str] | None = None) -> FrameResult:
    """Helper to build synthetic FrameResult objects for state-machine checkpoints."""
    detections: list[Detection] = []
    if elephant:
        detections.append(
            Detection(
                class_id=ELEPHANT_CLASS_ID,
                label="elephant",
                confidence=0.88,
                bbox=(10, 10, 200, 200),
                is_target=True,
            )
        )
    for label in non_targets or []:
        detections.append(
            Detection(
                class_id=0,
                label=label,
                confidence=0.80,
                bbox=(20, 20, 100, 180),
                is_target=False,
            )
        )
    return FrameResult(
        detections=detections,
        elephant_detected=elephant,
        max_elephant_conf=0.88 if elephant else 0.0,
        non_targets_seen=non_targets or [],
        inference_ms=12.0,
    )


class TestCheckpoints(unittest.TestCase):
    """Automated checkpoints verifying AI model, 5s scan flow, and Flask server."""

    def test_checkpoint_1_model_and_detector_ready(self):
        """Checkpoint 1: YOLO26n model file exists and runs inference without crashing."""
        self.assertTrue(DEFAULT_MODEL_PATH.exists(), f"Missing model: {DEFAULT_MODEL_PATH}")
        blank = np.zeros((480, 640, 3), dtype=np.uint8)
        result = server_mod.detector.detect(blank)
        self.assertFalse(result.elephant_detected)
        self.assertGreater(result.inference_ms, 0.0)

    def test_checkpoint_2_five_second_scan_no_elephant_sleeps(self):
        """Checkpoint 2: PIR wake -> 5s scan with non-targets/empty -> returns to STANDBY (sleep)."""
        fsm = FenceStateMachine(cooldown_s=10.0, verify_timeout_s=2.0)
        self.assertEqual(fsm.state, FenceState.STANDBY)

        # Simulate PIR waking up and scanning for 5 seconds with no elephant (e.g., person walking by)
        t = 100.0
        for step in range(10):
            motion_active = step < 10
            res = _make_result(elephant=False, non_targets=["person"])
            decision = fsm.update(motion_active=motion_active, frame_result=res, now=t + step * 0.5)
            self.assertFalse(decision.fence_live, "Relay must NOT trigger for non-targets")
            self.assertEqual(decision.state, FenceState.VERIFYING)

        # Simulate ESP32 /sleep notification after 5s scan with no elephant
        fsm.reset_to_standby()
        self.assertEqual(fsm.state, FenceState.STANDBY)

        # Also verify timeout fallback if /sleep packet was missed
        fsm2 = FenceStateMachine(cooldown_s=10.0, verify_timeout_s=2.0)
        fsm2.update(motion_active=True, frame_result=_make_result(False), now=200.0)
        self.assertEqual(fsm2.state, FenceState.VERIFYING)
        decision = fsm2.update(motion_active=False, frame_result=None, now=202.1)
        self.assertEqual(decision.state, FenceState.STANDBY)
        self.assertFalse(decision.fence_live)

    def test_checkpoint_3_five_second_scan_elephant_triggers_relay_and_cools_down(self):
        """Checkpoint 3: PIR wake -> elephant confirmed (3/5 hits) -> Relay ON -> cooldown -> OFF."""
        fsm = FenceStateMachine(cooldown_s=10.0, verify_timeout_s=2.0)

        # Frame 1..3: Elephant spotted during the 5s scan
        d1 = fsm.update(motion_active=True, frame_result=_make_result(True), now=10.0)
        self.assertEqual(d1.state, FenceState.VERIFYING)
        self.assertEqual(d1.hits_in_window, 1)
        self.assertFalse(d1.fence_live)

        d2 = fsm.update(motion_active=True, frame_result=_make_result(True), now=10.5)
        self.assertEqual(d2.hits_in_window, 2)
        self.assertFalse(d2.fence_live)

        d3 = fsm.update(motion_active=True, frame_result=_make_result(True), now=11.0)
        self.assertEqual(d3.state, FenceState.LIVE)
        self.assertTrue(d3.fence_live)
        self.assertEqual(d3.command, "ON")

        # Elephant leaves frame -> enters COOLDOWN (relay remains ON during cooldown)
        d4 = fsm.update(motion_active=True, frame_result=_make_result(False), now=12.0)
        self.assertEqual(d4.state, FenceState.COOLDOWN)
        self.assertTrue(d4.fence_live)

        # After 10s clear -> returns to STANDBY and commands Relay OFF
        d5 = fsm.update(motion_active=False, frame_result=None, now=21.5)
        self.assertEqual(d5.state, FenceState.STANDBY)
        self.assertFalse(d5.fence_live)
        self.assertEqual(d5.command, "OFF")

    def test_checkpoint_4_server_endpoints(self):
        """Checkpoint 4: Flask /health, /frame, and /sleep endpoints respond as expected."""
        client = server_mod.app.test_client()

        # 1. /health check
        resp = client.get("/health")
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertEqual(payload["status"], "ok")
        self.assertIn("buzzer", payload)
        self.assertIn("state", payload)

        # 2. /frame rejects invalid payload
        bad_resp = client.post("/frame", data=b"not-a-jpeg", content_type="image/jpeg")
        self.assertEqual(bad_resp.status_code, 400)

        # 3. /frame accepts valid JPEG
        img = np.zeros((240, 320, 3), dtype=np.uint8)
        ok, buf = cv2.imencode(".jpg", img)
        self.assertTrue(ok)
        good_resp = client.post("/frame", data=buf.tobytes(), content_type="image/jpeg")
        self.assertEqual(good_resp.status_code, 200)
        frame_json = good_resp.get_json()
        self.assertIsInstance(frame_json["buzzer"], bool)

        # 4. /sleep transitions VERIFYING -> STANDBY cleanly
        with server_mod.fsm_lock:
            server_mod.fsm.state = FenceState.VERIFYING
        with server_mod.lock:
            server_mod.new_frame = False
            server_mod.buzzer_cmd = False

        sleep_resp = client.post("/sleep")
        self.assertEqual(sleep_resp.status_code, 200)
        sleep_json = sleep_resp.get_json()
        self.assertEqual(sleep_json["state"], "STANDBY")
        self.assertFalse(sleep_json["buzzer"])


def run_optional_live_server_check(base_url: str) -> bool:
    """Optional check against a running server instance (e.g. http://127.0.0.1:5000)."""
    import urllib.request
    import json

    url = base_url.rstrip("/") + "/health"
    print(f"\n[LIVE SERVER CHECK] Querying {url} ...")
    try:
        with urllib.request.urlopen(url, timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        print(f"[PASS] Live server responded: {data}")
        return True
    except Exception as exc:
        print(f"[FAIL] Could not reach live server at {url}: {exc}")
        return False


def run_optional_webcam_check() -> bool:
    """Optional check that PC webcam index 0 opens and returns a frame."""
    print("\n[WEBCAM CHECK] Opening webcam index 0 ...")
    cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        print("[FAIL] Could not open webcam index 0.")
        return False
    ok, frame = cap.read()
    cap.release()
    if not ok or frame is None:
        print("[FAIL] Webcam opened but failed to read a frame.")
        return False
    print(f"[PASS] Webcam captured frame shape={frame.shape}")
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Smart Elephant Fence Checkpoint Suite")
    parser.add_argument("--live-server", default=None, help="Check a running server URL, e.g. http://127.0.0.1:5000")
    parser.add_argument("--webcam", action="store_true", help="Also verify local PC webcam capture")
    args, remaining = parser.parse_known_args()

    print("=" * 60)
    print("  SMART ELEPHANT FENCE - PC & AI CHECKPOINT SUITE")
    print("=" * 60)

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestCheckpoints)
    result = unittest.TextTestRunner(verbosity=2).run(suite)

    extra_ok = True
    if args.live_server:
        extra_ok &= run_optional_live_server_check(args.live_server)
    if args.webcam:
        extra_ok &= run_optional_webcam_check()

    sys.exit(0 if (result.wasSuccessful() and extra_ok) else 1)
