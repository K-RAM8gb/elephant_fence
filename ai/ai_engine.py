from __future__ import annotations

from collections import deque
from dataclasses import dataclass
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
    MONITORING = "MONITORING"  # Always-on continuous vision, fence SAFE
    LIVE = "LIVE"              # Elephant confirmed, fence ENERGIZED
    COOLDOWN = "COOLDOWN"      # Elephant left frame, counting down to SAFE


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
    alert_seq: int = 0
    command: Optional[str] = None          # "ON", "OFF", "KEEP_ALIVE", or None
    event_log: Optional[str] = None
    cooldown_remaining_s: float = 0.0
    hits_in_window: int = 0


MODELS_DIR = Path(__file__).resolve().parent / "models"
DEFAULT_OPENVINO_MODEL_DIR = MODELS_DIR / "yolo26n_openvino_model"
DEFAULT_PT_MODEL_PATH = MODELS_DIR / "yolo26n.pt"
DEFAULT_MODEL_PATH = (
    DEFAULT_OPENVINO_MODEL_DIR
    if DEFAULT_OPENVINO_MODEL_DIR.is_dir()
    else DEFAULT_PT_MODEL_PATH
)


def resolve_model_path(model_path: Optional[str] = None) -> Path:
    """Resolve explicit model path, otherwise prefer OpenVINO export over .pt."""
    if model_path is not None:
        candidate = Path(model_path)
        if candidate.exists():
            return candidate
    if DEFAULT_OPENVINO_MODEL_DIR.is_dir():
        return DEFAULT_OPENVINO_MODEL_DIR
    return DEFAULT_PT_MODEL_PATH


def is_night_frame(frame: np.ndarray) -> bool:
    """Return True for IR/monochrome/low-saturation or dark low-light frames."""
    if frame.size == 0:
        return False
    if frame.ndim == 2 or (frame.ndim == 3 and frame.shape[2] == 1):
        return True
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    mean_s = float(hsv[:, :, 1].mean())
    mean_v = float(hsv[:, :, 2].mean())
    return mean_s < 40.0 or mean_v < 75.0


def enhance_night_frame(
    frame: np.ndarray,
    clahe: Optional[cv2.CLAHE] = None,
) -> np.ndarray:
    """Apply dark-frame gamma lift and LAB-channel CLAHE contrast enhancement."""
    bgr = (
        cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
        if frame.ndim == 2 or (frame.ndim == 3 and frame.shape[2] == 1)
        else frame
    )
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
    l_chan, a_chan, b_chan = cv2.split(lab)

    mean_l = float(l_chan.mean())
    if mean_l < 85.0:
        gamma = min(1.6, max(1.1, 95.0 / max(mean_l, 20.0)))
        inv_gamma = 1.0 / gamma
        lut = np.array(
            [((i / 255.0) ** inv_gamma) * 255.0 for i in range(256)],
            dtype=np.uint8,
        )
        l_chan = cv2.LUT(l_chan, lut)

    if clahe is None:
        clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
    l_chan = clahe.apply(l_chan)
    return cv2.cvtColor(cv2.merge([l_chan, a_chan, b_chan]), cv2.COLOR_LAB2BGR)


class ElephantDetector:
    """Offline YOLO26n detector with target vs. non-target filtering and night enhancement."""

    def __init__(
        self,
        model_path: Optional[str] = None,
        elephant_conf: float = 0.45,
        non_target_conf: float = 0.40,
        imgsz: int = 480,
        device: str = "cpu",
        night_enhance: bool = True,
        night_elephant_conf: Optional[float] = 0.35,
    ) -> None:
        resolved = resolve_model_path(model_path)
        self.model_path = str(resolved)
        self.model = YOLO(self.model_path, task="detect")
        self.elephant_conf = elephant_conf
        self.non_target_conf = non_target_conf
        self.imgsz = imgsz
        self.device = device
        self.night_enhance = night_enhance
        self.night_elephant_conf = (
            min(elephant_conf, night_elephant_conf)
            if night_elephant_conf is not None
            else elephant_conf
        )
        self._min_conf = min(elephant_conf, self.night_elephant_conf, non_target_conf)
        self._clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))

        # Warm up model once so initial frames have no cold-start lag
        dummy = np.zeros((imgsz, imgsz, 3), dtype=np.uint8)
        self.model.predict(
            dummy,
            imgsz=self.imgsz,
            conf=self._min_conf,
            classes=WATCHED_CLASS_IDS,
            device=self.device,
            verbose=False,
        )

    def _parse_results(
        self,
        results,
        elephant_threshold: float,
    ) -> Tuple[List[Detection], List[str], float]:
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
                if is_target and conf >= elephant_threshold:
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

        return detections, non_targets_seen, max_elephant_conf

    def detect(self, frame: np.ndarray) -> FrameResult:
        t0 = time.perf_counter()
        if frame.ndim == 2 or (frame.ndim == 3 and frame.shape[2] == 1):
            frame = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
        night_mode = self.night_enhance and is_night_frame(frame)
        elephant_threshold = (
            self.night_elephant_conf if night_mode else self.elephant_conf
        )

        results = self.model.predict(
            frame,
            imgsz=self.imgsz,
            conf=self._min_conf,
            classes=WATCHED_CLASS_IDS,
            device=self.device,
            verbose=False,
        )
        detections, non_targets_seen, max_elephant_conf = self._parse_results(
            results, elephant_threshold
        )

        # In night/IR frames where raw pass misses elephants, retry with CLAHE + gamma lift
        if night_mode and max_elephant_conf == 0.0 and float(frame.std()) >= 3.0:
            enhanced = enhance_night_frame(frame, clahe=self._clahe)
            enh_results = self.model.predict(
                enhanced,
                imgsz=self.imgsz,
                conf=self._min_conf,
                classes=WATCHED_CLASS_IDS,
                device=self.device,
                verbose=False,
            )
            enh_dets, enh_non_targets, enh_max_conf = self._parse_results(
                enh_results, elephant_threshold
            )
            if enh_max_conf > 0.0:
                detections = enh_dets
                non_targets_seen = enh_non_targets
                max_elephant_conf = enh_max_conf

        inference_ms = (time.perf_counter() - t0) * 1000.0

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
        window_size: int = 5,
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
            f"AI: {result.inference_ms:.1f}ms | HITS: {decision.hits_in_window}/{window_size}"
        )
        if decision.state == FenceState.COOLDOWN:
            hud += f" | COOLDOWN: {decision.cooldown_remaining_s:.1f}s"

        cv2.rectangle(annotated, (0, 0), (annotated.shape[1], 36), banner_color, -1)
        cv2.putText(
            annotated,
            hud,
            (10, 24),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.50,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )
        return annotated


class FenceStateMachine:
    """
    Always-on 3-state FSM (MONITORING -> LIVE -> COOLDOWN) with
    5-frame sliding-window confirmation and 10-second auto-cooldown.
    """

    def __init__(
        self,
        window_size: int = 5,
        confirm_hits: int = 3,
        cooldown_s: float = 10.0,
        heartbeat_interval_s: float = 5.0,
    ) -> None:
        self.window_size = window_size
        self.confirm_hits = confirm_hits
        self.cooldown_s = cooldown_s
        self.heartbeat_interval_s = heartbeat_interval_s

        self.state = FenceState.MONITORING
        self.alert_seq: int = 0
        self._window: deque[bool] = deque(maxlen=window_size)
        self._last_elephant_ts: float = 0.0
        self._last_heartbeat_ts: float = 0.0

    @property
    def is_fence_live(self) -> bool:
        return self.state in (FenceState.LIVE, FenceState.COOLDOWN)

    def update(
        self,
        frame_result: Optional[FrameResult],
        now: Optional[float] = None,
    ) -> DecisionOutput:
        now = time.monotonic() if now is None else now
        prev_fence_live = self.is_fence_live
        command: Optional[str] = None
        event_log: Optional[str] = None

        # Record frame inference result into sliding confirmation window
        elephant_seen = bool(frame_result and frame_result.elephant_detected)
        if frame_result is not None:
            self._window.append(elephant_seen)
            if elephant_seen:
                self._last_elephant_ts = now

        hits = sum(self._window)

        # 1. MONITORING -> LIVE on 3/5 elephant hits
        if self.state == FenceState.MONITORING:
            if hits >= self.confirm_hits:
                self.state = FenceState.LIVE
                self._last_heartbeat_ts = now
                command = "ON"
                conf_val = frame_result.max_elephant_conf if frame_result else 0.0
                event_log = (
                    f"ELEPHANT CONFIRMED ({hits}/{self._window.maxlen} frames, "
                    f"conf={conf_val:.2f}) -> FENCE LIVE"
                )

        # 2. LIVE -> COOLDOWN once elephant leaves frame (or frames stop arriving)
        elif self.state == FenceState.LIVE:
            if not elephant_seen:
                self.state = FenceState.COOLDOWN
                event_log = f"Elephant out of frame -> {self.cooldown_s:.0f}s cooldown started"
            elif (now - self._last_heartbeat_ts) >= self.heartbeat_interval_s:
                self._last_heartbeat_ts = now
                command = "KEEP_ALIVE"

        # 3. COOLDOWN -> LIVE (if elephant returns) or MONITORING (after cooldown clear)
        elif self.state == FenceState.COOLDOWN:
            elapsed = now - self._last_elephant_ts
            if elephant_seen:
                self.state = FenceState.LIVE
                self._last_heartbeat_ts = now
                command = "KEEP_ALIVE"
                event_log = "Elephant re-entered frame -> cooldown cancelled, FENCE LIVE"
            elif elapsed >= self.cooldown_s:
                self.state = FenceState.MONITORING
                self._window.clear()
                hits = 0
                command = "OFF"
                event_log = f"Frame clear for {self.cooldown_s:.0f}s -> FENCE SAFE (MONITORING)"
            elif (now - self._last_heartbeat_ts) >= self.heartbeat_interval_s:
                self._last_heartbeat_ts = now
                command = "KEEP_ALIVE"

        fence_live = self.is_fence_live
        if fence_live != prev_fence_live:
            self.alert_seq += 1

        cooldown_rem = (
            max(0.0, self.cooldown_s - (now - self._last_elephant_ts))
            if self.state == FenceState.COOLDOWN
            else 0.0
        )

        return DecisionOutput(
            state=self.state,
            fence_live=fence_live,
            alert_seq=self.alert_seq,
            command=command,
            event_log=event_log,
            cooldown_remaining_s=cooldown_rem,
            hits_in_window=hits,
        )

    def reset_to_monitoring(self) -> None:
        """Immediately return to MONITORING and clear the confirmation window."""
        was_live = self.is_fence_live
        self.state = FenceState.MONITORING
        self._window.clear()
        if was_live:
            self.alert_seq += 1
