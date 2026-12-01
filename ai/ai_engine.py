from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
import time
from typing import List, Optional, Tuple

import cv2
import numpy as np
from ultralytics import YOLO


# Exact COCO class IDs used by Ultralytics YOLO
ELEPHANT_CLASS_ID = 20
NON_TARGET_CLASS_IDS = {
    0: "person",
    16: "dog",
    17: "horse",
    18: "sheep",
    19: "cow",
    21: "bear",
}
WATCHED_CLASS_IDS = [ELEPHANT_CLASS_ID, *NON_TARGET_CLASS_IDS.keys()]


class FenceState(str, Enum):
    STANDBY = "STANDBY"       # PIR quiet, AI idle, fence SAFE
    VERIFYING = "VERIFYING"   # PIR woke AI, inspecting frames, fence SAFE
    LIVE = "LIVE"             # Elephant confirmed, fence ENERGIZED
    COOLDOWN = "COOLDOWN"     # Elephant left frame, counting down to SAFE


@dataclass
class Detection:
    class_id: int
    label: str
    confidence: float
    bbox: Tuple[int, int, int, int]  # (x1, y1, x2, y2)
    is_target: bool


@dataclass
class FrameResult:
    detections: List[Detection]
    elephant_detected: bool
    max_elephant_conf: float
    non_targets_seen: List[str]
    inference_ms: float


@dataclass
class DecisionOutput:
    state: FenceState
    fence_live: bool
    command: Optional[str] = None          # "ON", "OFF", "KEEP_ALIVE", or None
    event_log: Optional[str] = None
    cooldown_remaining_s: float = 0.0
    hits_in_window: int = 0


DEFAULT_MODEL_PATH = Path(__file__).resolve().parent / "models" / "yolo26n.pt"


class ElephantDetector:
    """Offline YOLO26n detector with target vs. non-target filtering."""

    def __init__(
        self,
        model_path: Optional[str] = None,
        elephant_conf: float = 0.45,
        non_target_conf: float = 0.40,
        imgsz: int = 480,
        device: str = "cpu",
    ) -> None:
        if model_path is None or not Path(model_path).exists():
            model_path = str(DEFAULT_MODEL_PATH)

        self.model = YOLO(model_path, task="detect")
        self.elephant_conf = elephant_conf
        self.non_target_conf = non_target_conf
        self.imgsz = imgsz
        self.device = device
        self._min_conf = min(elephant_conf, non_target_conf)

        # Warm up model once so first PIR trigger has no cold-start lag
        dummy = np.zeros((imgsz, imgsz, 3), dtype=np.uint8)
        self.model.predict(
            dummy,
            imgsz=self.imgsz,
            conf=self._min_conf,
            classes=WATCHED_CLASS_IDS,
            device=self.device,
            verbose=False,
        )

    def detect(self, frame: np.ndarray) -> FrameResult:
        t0 = time.perf_counter()
        results = self.model.predict(
            frame,
            imgsz=self.imgsz,
            conf=self._min_conf,
            classes=WATCHED_CLASS_IDS,
            device=self.device,
            verbose=False,
        )
        inference_ms = (time.perf_counter() - t0) * 1000.0

        detections: List[Detection] = []
        non_targets_seen: List[str] = []
        max_elephant_conf = 0.0

        boxes = results[0].boxes if results else None
        if boxes is not None and len(boxes) > 0:
            xyxy_list = boxes.xyxy.cpu().numpy()
            cls_list = boxes.cls.cpu().numpy().astype(int)
            conf_list = boxes.conf.cpu().numpy()

            for (x1, y1, x2, y2), cls_id, conf in zip(xyxy_list, cls_list, conf_list):
                is_target = cls_id == ELEPHANT_CLASS_ID
                if is_target and conf >= self.elephant_conf:
                    max_elephant_conf = max(max_elephant_conf, float(conf))
                    detections.append(
                        Detection(
                            class_id=cls_id,
                            label="elephant",
                            confidence=float(conf),
                            bbox=(int(x1), int(y1), int(x2), int(y2)),
                            is_target=True,
                        )
                    )
                elif not is_target and conf >= self.non_target_conf:
                    label = NON_TARGET_CLASS_IDS.get(cls_id, str(cls_id))
                    non_targets_seen.append(label)
                    detections.append(
                        Detection(
                            class_id=cls_id,
                            label=label,
                            confidence=float(conf),
                            bbox=(int(x1), int(y1), int(x2), int(y2)),
                            is_target=False,
                        )
                    )

        return FrameResult(
            detections=detections,
            elephant_detected=max_elephant_conf > 0.0,
            max_elephant_conf=max_elephant_conf,
            non_targets_seen=sorted(set(non_targets_seen)),
            inference_ms=inference_ms,
        )

    @staticmethod
    def draw_overlay(
        frame: np.ndarray,
        result: FrameResult,
        decision: DecisionOutput,
    ) -> np.ndarray:
        """Annotates bounding boxes and status HUD on a copy of the frame."""
        annotated = frame.copy()

        for det in result.detections:
            x1, y1, x2, y2 = det.bbox
            if det.is_target:
                color = (0, 0, 255)  # Red for elephant (TRIGGER)
                tag = f"ELEPHANT {det.confidence:.2f} [TRIGGER]"
            else:
                color = (0, 200, 0)  # Green for safe non-target (IGNORED)
                tag = f"{det.label.upper()} {det.confidence:.2f} [SAFE/IGNORED]"

            cv2.rectangle(annotated, (x1, y1), (x2, y2), color, 2)
            cv2.putText(
                annotated,
                tag,
                (x1, max(20, y1 - 8)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                color,
                2,
                cv2.LINE_AA,
            )

        # Status banner at top
        banner_color = (0, 0, 200) if decision.fence_live else (40, 140, 40)
        fence_text = "FENCE: LIVE" if decision.fence_live else "FENCE: SAFE"
        hud = (
            f"{fence_text} | STATE: {decision.state.value} | "
            f"AI: {result.inference_ms:.1f}ms | HITS: {decision.hits_in_window}/5"
        )
        if decision.state == FenceState.COOLDOWN:
            hud += f" | COOLDOWN: {decision.cooldown_remaining_s:.1f}s"

        cv2.rectangle(annotated, (0, 0), (annotated.shape[1], 36), banner_color, -1)
        cv2.putText(
            annotated,
            hud,
            (10, 24),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )
        return annotated


class FenceStateMachine:
    """
    Controls smart-trigger transitions with sliding-window hysteresis
    and a 10-second auto-cooldown.
    """

    def __init__(
        self,
        window_size: int = 5,
        confirm_hits: int = 3,
        cooldown_s: float = 10.0,
        verify_timeout_s: float = 8.0,
        heartbeat_interval_s: float = 5.0,
    ) -> None:
        self.confirm_hits = confirm_hits
        self.cooldown_s = cooldown_s
        self.verify_timeout_s = verify_timeout_s
        self.heartbeat_interval_s = heartbeat_interval_s

        self.state = FenceState.STANDBY
        self._window: deque[bool] = deque(maxlen=window_size)
        self._last_motion_ts: float = 0.0
        self._last_elephant_ts: float = 0.0
        self._last_heartbeat_ts: float = 0.0

    def update(
        self,
        motion_active: bool,
        frame_result: Optional[FrameResult],
        now: Optional[float] = None,
    ) -> DecisionOutput:
        now = time.monotonic() if now is None else now
        command: Optional[str] = None
        event_log: Optional[str] = None

        if motion_active:
            self._last_motion_ts = now

        # 1. STANDBY -> VERIFYING when PIR triggers
        if self.state == FenceState.STANDBY:
            if not motion_active:
                return DecisionOutput(
                    state=self.state,
                    fence_live=False,
                    command=command,
                    event_log=event_log,
                )
            self.state = FenceState.VERIFYING
            self._window.clear()
            event_log = "PIR motion detected -> AI verification started"
            if frame_result is None:
                return DecisionOutput(
                    state=self.state,
                    fence_live=False,
                    command=command,
                    event_log=event_log,
                )

        # Record frame inference result into sliding confirmation window
        elephant_seen = bool(frame_result and frame_result.elephant_detected)
        if frame_result is not None:
            self._window.append(elephant_seen)
            if elephant_seen:
                self._last_elephant_ts = now

        hits = sum(self._window)

        # 2. VERIFYING -> LIVE (on 3/5 elephant hits) or back to STANDBY
        if self.state == FenceState.VERIFYING:
            if hits >= self.confirm_hits:
                self.state = FenceState.LIVE
                self._last_heartbeat_ts = now
                command = "ON"
                event_log = (
                    f"ELEPHANT CONFIRMED ({hits}/{self._window.maxlen} frames, "
                    f"conf={frame_result.max_elephant_conf:.2f}) -> FENCE LIVE"
                )
            elif not motion_active and (now - self._last_motion_ts) >= self.verify_timeout_s:
                self.state = FenceState.STANDBY
                self._window.clear()
                rejected = (
                    ", ".join(frame_result.non_targets_seen)
                    if frame_result and frame_result.non_targets_seen
                    else "none"
                )
                event_log = f"No elephant confirmed (non-targets: {rejected}) -> STANDBY"

        # 3. LIVE -> COOLDOWN once elephant leaves frame
        elif self.state == FenceState.LIVE:
            if not elephant_seen:
                self.state = FenceState.COOLDOWN
                event_log = f"Elephant out of frame -> {self.cooldown_s:.0f}s cooldown started"
            elif (now - self._last_heartbeat_ts) >= self.heartbeat_interval_s:
                self._last_heartbeat_ts = now
                command = "KEEP_ALIVE"

        # 4. COOLDOWN -> LIVE (if elephant returns) or STANDBY (after 10s clear)
        elif self.state == FenceState.COOLDOWN:
            elapsed = now - self._last_elephant_ts
            if elephant_seen:
                self.state = FenceState.LIVE
                self._last_heartbeat_ts = now
                command = "KEEP_ALIVE"
                event_log = "Elephant re-entered frame -> cooldown cancelled, FENCE LIVE"
            elif elapsed >= self.cooldown_s:
                self.state = FenceState.STANDBY
                self._window.clear()
                command = "OFF"
                event_log = f"Frame clear for {self.cooldown_s:.0f}s -> FENCE SAFE (STANDBY)"
            elif (now - self._last_heartbeat_ts) >= self.heartbeat_interval_s:
                self._last_heartbeat_ts = now
                command = "KEEP_ALIVE"

        fence_live = self.state in (FenceState.LIVE, FenceState.COOLDOWN)
        cooldown_rem = (
            max(0.0, self.cooldown_s - (now - self._last_elephant_ts))
            if self.state == FenceState.COOLDOWN
            else 0.0
        )

        return DecisionOutput(
            state=self.state,
            fence_live=fence_live,
            command=command,
            event_log=event_log,
            cooldown_remaining_s=cooldown_rem,
            hits_in_window=hits,
        )

    def reset_to_standby(self) -> None:
        """Immediately return to STANDBY and clear the confirmation window."""
        self.state = FenceState.STANDBY
        self._window.clear()