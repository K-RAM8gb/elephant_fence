import sys
import unittest
from pathlib import Path

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ai.ai_engine import (
    DEFAULT_OPENVINO_MODEL_DIR,
    ELEPHANT_CLASS_ID,
    NON_TARGET_CLASS_IDS,
    Detection,
    ElephantDetector,
    FenceState,
    FenceStateMachine,
    FrameResult,
    enhance_night_frame,
    is_night_frame,
    resolve_model_path,
)
from server import server as server_mod


def _make_result(
    elephant: bool = False,
    non_targets: list[str] | None = None,
    conf: float = 0.85,
) -> FrameResult:
    detections: list[Detection] = []
    if elephant:
        detections.append(
            Detection(
                class_id=ELEPHANT_CLASS_ID,
                label="elephant",
                confidence=conf,
                bbox=(20, 20, 220, 220),
                is_target=True,
            )
        )
    reverse_map = {name: cid for cid, name in NON_TARGET_CLASS_IDS.items()}
    for label in non_targets or []:
        detections.append(
            Detection(
                class_id=reverse_map.get(label, 0),
                label=label,
                confidence=0.80,
                bbox=(40, 40, 120, 180),
                is_target=False,
            )
        )
    return FrameResult(
        detections=detections,
        elephant_detected=elephant,
        max_elephant_conf=conf if elephant else 0.0,
        non_targets_seen=non_targets or [],
        inference_ms=10.0,
    )


class TestFenceStateMachine(unittest.TestCase):
    def test_three_of_five_elephant_confirmation(self):
        """Requires 3 elephant hits within a 5-frame sliding window to enter LIVE."""
        fsm = FenceStateMachine(window_size=5, confirm_hits=3, cooldown_s=10.0)
        self.assertEqual(fsm.state, FenceState.MONITORING)
        self.assertEqual(fsm.alert_seq, 0)

        # Pattern over 5 frames: True, False, True, False, True -> 3/5 hits
        d1 = fsm.update(_make_result(elephant=True), now=1.0)
        self.assertEqual(d1.state, FenceState.MONITORING)
        self.assertFalse(d1.fence_live)
        self.assertEqual(d1.hits_in_window, 1)
        self.assertEqual(d1.alert_seq, 0)

        d2 = fsm.update(_make_result(elephant=False), now=1.2)
        self.assertEqual(d2.state, FenceState.MONITORING)
        self.assertFalse(d2.fence_live)
        self.assertEqual(d2.hits_in_window, 1)

        d3 = fsm.update(_make_result(elephant=True), now=1.4)
        self.assertEqual(d3.state, FenceState.MONITORING)
        self.assertFalse(d3.fence_live)
        self.assertEqual(d3.hits_in_window, 2)

        d4 = fsm.update(_make_result(elephant=False), now=1.6)
        self.assertEqual(d4.state, FenceState.MONITORING)
        self.assertFalse(d4.fence_live)
        self.assertEqual(d4.hits_in_window, 2)

        d5 = fsm.update(_make_result(elephant=True), now=1.8)
        self.assertEqual(d5.state, FenceState.LIVE)
        self.assertTrue(d5.fence_live)
        self.assertEqual(d5.hits_in_window, 3)
        self.assertEqual(d5.command, "ON")
        self.assertEqual(d5.alert_seq, 1)

    def test_one_or_two_frame_flicker_rejected(self):
        """1-2 transient elephant hits followed by clear frames must stay in MONITORING."""
        fsm = FenceStateMachine(window_size=5, confirm_hits=3, cooldown_s=10.0)

        # 2 hits then 5 misses -> window slides out and drops back to 0 hits
        fsm.update(_make_result(elephant=True), now=10.0)
        d2 = fsm.update(_make_result(elephant=True), now=10.2)
        self.assertEqual(d2.state, FenceState.MONITORING)
        self.assertEqual(d2.hits_in_window, 2)
        self.assertFalse(d2.fence_live)

        for step in range(5):
            d = fsm.update(_make_result(elephant=False), now=10.4 + step * 0.2)
            self.assertEqual(d.state, FenceState.MONITORING)
            self.assertFalse(d.fence_live)
            self.assertEqual(d.alert_seq, 0)

        self.assertEqual(d.hits_in_window, 0)

    def test_non_target_rejection(self):
        """Non-target classes (person, cow, dog) never trigger the fence."""
        fsm = FenceStateMachine(window_size=5, confirm_hits=3, cooldown_s=10.0)
        for i in range(10):
            d = fsm.update(_make_result(elephant=False, non_targets=["person", "cow", "dog"]), now=20.0 + i * 0.3)
            self.assertEqual(d.state, FenceState.MONITORING)
            self.assertFalse(d.fence_live)
            self.assertEqual(d.hits_in_window, 0)
            self.assertEqual(d.alert_seq, 0)

    def test_ten_second_cooldown_completion_and_alert_seq(self):
        """LIVE -> COOLDOWN keeps fence_live=True for 10s, then returns to MONITORING."""
        fsm = FenceStateMachine(window_size=5, confirm_hits=3, cooldown_s=10.0)

        # Confirm elephant at t=50.0..50.4
        fsm.update(_make_result(elephant=True), now=50.0)
        fsm.update(_make_result(elephant=True), now=50.2)
        d_live = fsm.update(_make_result(elephant=True), now=50.4)
        self.assertEqual(d_live.state, FenceState.LIVE)
        self.assertTrue(d_live.fence_live)
        self.assertEqual(d_live.alert_seq, 1)

        # Elephant leaves at t=51.0 -> COOLDOWN (fence_live remains True, alert_seq unchanged)
        d_cool1 = fsm.update(_make_result(elephant=False), now=51.0)
        self.assertEqual(d_cool1.state, FenceState.COOLDOWN)
        self.assertTrue(d_cool1.fence_live)
        self.assertEqual(d_cool1.alert_seq, 1)
        self.assertAlmostEqual(d_cool1.cooldown_remaining_s, 9.4, places=2)

        # Still in COOLDOWN at t=60.3 (9.9s since last elephant at 50.4)
        d_cool2 = fsm.update(None, now=60.3)
        self.assertEqual(d_cool2.state, FenceState.COOLDOWN)
        self.assertTrue(d_cool2.fence_live)
        self.assertEqual(d_cool2.alert_seq, 1)

        # Expires at t=60.4 (>= 10.0s since last elephant at 50.4) -> MONITORING, alert_seq increments
        d_done = fsm.update(None, now=60.4)
        self.assertEqual(d_done.state, FenceState.MONITORING)
        self.assertFalse(d_done.fence_live)
        self.assertEqual(d_done.command, "OFF")
        self.assertEqual(d_done.alert_seq, 2)

    def test_cooldown_cancelled_on_elephant_reentry(self):
        """Elephant re-entering during COOLDOWN cancels cooldown and returns to LIVE."""
        fsm = FenceStateMachine(window_size=5, confirm_hits=3, cooldown_s=10.0)

        fsm.update(_make_result(elephant=True), now=100.0)
        fsm.update(_make_result(elephant=True), now=100.2)
        fsm.update(_make_result(elephant=True), now=100.4)

        # Enter COOLDOWN
        d_cool = fsm.update(_make_result(elephant=False), now=101.0)
        self.assertEqual(d_cool.state, FenceState.COOLDOWN)
        self.assertTrue(d_cool.fence_live)
        self.assertEqual(d_cool.alert_seq, 1)

        # Re-enter at t=106.0 -> back to LIVE without toggling fence_live or alert_seq
        d_reenter = fsm.update(_make_result(elephant=True), now=106.0)
        self.assertEqual(d_reenter.state, FenceState.LIVE)
        self.assertTrue(d_reenter.fence_live)
        self.assertEqual(d_reenter.alert_seq, 1)

        # Leaves again at t=107.0; timer must measure from 106.0 (not 100.4)
        d_cool2 = fsm.update(_make_result(elephant=False), now=107.0)
        self.assertEqual(d_cool2.state, FenceState.COOLDOWN)
        self.assertAlmostEqual(d_cool2.cooldown_remaining_s, 9.0, places=2)

        # At t=115.9 -> still in COOLDOWN
        d_still = fsm.update(None, now=115.9)
        self.assertEqual(d_still.state, FenceState.COOLDOWN)
        self.assertTrue(d_still.fence_live)

        # At t=116.0 -> 10s elapsed since 106.0 -> MONITORING
        d_clear = fsm.update(None, now=116.0)
        self.assertEqual(d_clear.state, FenceState.MONITORING)
        self.assertFalse(d_clear.fence_live)
        self.assertEqual(d_clear.alert_seq, 2)


class TestModelAndServerContract(unittest.TestCase):
    def test_auto_prefers_openvino_model(self):
        resolved = resolve_model_path(None)
        if DEFAULT_OPENVINO_MODEL_DIR.is_dir():
            self.assertEqual(resolved, DEFAULT_OPENVINO_MODEL_DIR)
        self.assertTrue(resolved.exists())

        blank = np.zeros((480, 640, 3), dtype=np.uint8)
        result = server_mod.detector.detect(blank)
        self.assertFalse(result.elephant_detected)
        self.assertGreater(result.inference_ms, 0.0)

    def test_server_frame_and_health_json_contract(self):
        client = server_mod.app.test_client()

        health = client.get("/health")
        self.assertEqual(health.status_code, 200)
        h_json = health.get_json()
        self.assertEqual(h_json["status"], "ok")
        self.assertIn("fence", h_json)
        self.assertIn("state", h_json)
        self.assertIn("alert_seq", h_json)

        bad = client.post("/frame", data=b"invalid", content_type="image/jpeg")
        self.assertEqual(bad.status_code, 400)

        img = np.zeros((240, 320, 3), dtype=np.uint8)
        ok, buf = cv2.imencode(".jpg", img)
        self.assertTrue(ok)
        resp = client.post("/frame", data=buf.tobytes(), content_type="image/jpeg")
        self.assertEqual(resp.status_code, 200)
        payload = resp.get_json()
        self.assertIsInstance(payload["fence"], bool)
        self.assertIn(payload["state"], ("MONITORING", "LIVE", "COOLDOWN"))
        self.assertIsInstance(payload["alert_seq"], int)

    def test_night_frame_detection_and_enhancement(self):
        # 2D grayscale and dark BGR images are classified as night frames
        gray_2d = np.full((120, 160), 90, dtype=np.uint8)
        self.assertTrue(is_night_frame(gray_2d))

        dark_bgr = np.full((120, 160, 3), 30, dtype=np.uint8)
        self.assertTrue(is_night_frame(dark_bgr))

        # Bright saturated daytime frame is not classified as night
        day_bgr = np.zeros((120, 160, 3), dtype=np.uint8)
        day_bgr[:, :] = (40, 200, 120)
        self.assertFalse(is_night_frame(day_bgr))

        # Enhancement lifts dark-frame brightness and preserves BGR shape
        rng = np.random.default_rng(42)
        noisy_dark = rng.integers(10, 50, size=(120, 160, 3), dtype=np.uint8)
        enhanced = enhance_night_frame(noisy_dark)
        self.assertEqual(enhanced.shape, noisy_dark.shape)
        self.assertGreater(float(enhanced.mean()), float(noisy_dark.mean()))

        # Detector handles 2D grayscale input safely without crashing
        res = server_mod.detector.detect(gray_2d)
        self.assertFalse(res.elephant_detected)


if __name__ == "__main__":
    unittest.main()
