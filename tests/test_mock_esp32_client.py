"""
Mock ESP32-S3-CAM HTTP Client for testing server/server.py without hardware.

Examples:
    python tests/test_mock_esp32_client.py --count 30 --fps 10
    python tests/test_mock_esp32_client.py --source path/to/elephant.mp4 --fps 10
    python tests/test_mock_esp32_client.py --source path/to/elephant.jpg --count 20
"""

import argparse
from pathlib import Path
import time
import unittest

import cv2
import numpy as np
import requests


def encode_jpeg(frame: np.ndarray, quality: int = 80) -> bytes:
    """Encode a BGR OpenCV image into JPEG bytes."""
    ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        raise RuntimeError("Failed to encode frame to JPEG")
    return buf.tobytes()


def make_dummy_jpeg(width: int = 640, height: int = 480, frame_idx: int = 0, quality: int = 80) -> bytes:
    """Generate a synthetic VGA JPEG frame matching ESP32-S3-CAM output."""
    canvas = np.zeros((height, width, 3), dtype=np.uint8)
    cv2.putText(
        canvas,
        f"MOCK ESP32-S3 FRAME #{frame_idx}",
        (30, 60),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.9,
        (0, 220, 255),
        2,
    )
    return encode_jpeg(canvas, quality=quality)


def iter_source_jpegs(source: str | None, count: int, quality: int):
    """Yield JPEG payloads from an image file, video file, or dummy generator."""
    if source is None:
        for idx in range(count):
            yield make_dummy_jpeg(frame_idx=idx, quality=quality)
        return

    src_path = Path(source)
    if not src_path.exists():
        raise FileNotFoundError(f"Source file not found: {source}")

    if src_path.suffix.lower() in {".jpg", ".jpeg", ".png", ".bmp", ".webp"}:
        img = cv2.imread(str(src_path))
        if img is None:
            raise RuntimeError(f"Could not read image: {source}")
        payload = encode_jpeg(img, quality=quality)
        for _ in range(count):
            yield payload
        return

    cap = cv2.VideoCapture(str(src_path))
    if not cap.isOpened():
        raise RuntimeError(f"Could not open video: {source}")
    try:
        sent = 0
        while sent < count:
            ok, frame = cap.read()
            if not ok:
                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ok, frame = cap.read()
                if not ok:
                    break
            yield encode_jpeg(frame, quality=quality)
            sent += 1
    finally:
        cap.release()


def run_mock_stream(url: str, source: str | None, count: int, fps: float, quality: int) -> None:
    interval = (1.0 / fps) if fps > 0 else 0.0
    latencies_ms: list[float] = []

    with requests.Session() as session:
        session.headers.update(
            {
                "Content-Type": "image/jpeg",
                "Connection": "keep-alive",
            }
        )

        print(f"[MOCK ESP32] Posting {count} frames to {url} (target {fps:.1f} FPS, HTTP/1.1 keep-alive)...")
        t_start = time.perf_counter()

        for idx, payload in enumerate(iter_source_jpegs(source, count, quality), start=1):
            t0 = time.perf_counter()
            resp = session.post(url, data=payload, timeout=5.0)
            rtt_ms = (time.perf_counter() - t0) * 1000.0
            latencies_ms.append(rtt_ms)

            resp.raise_for_status()
            data = resp.json()
            print(
                f"  [{idx:03d}/{count:03d}] {len(payload):6d} B | {rtt_ms:5.1f} ms | "
                f"fence={data.get('fence')} state={data.get('state')} alert_seq={data.get('alert_seq')}"
            )

            if interval > 0:
                elapsed = time.perf_counter() - t0
                if elapsed < interval:
                    time.sleep(interval - elapsed)

        total_s = time.perf_counter() - t_start
        avg_ms = sum(latencies_ms) / len(latencies_ms) if latencies_ms else 0.0
        eff_fps = len(latencies_ms) / total_s if total_s > 0 else 0.0
        print(
            f"[DONE] Sent {len(latencies_ms)} frames in {total_s:.2f}s "
            f"({eff_fps:.2f} FPS, avg RTT={avg_ms:.1f} ms)"
        )


class TestMockEsp32Helpers(unittest.TestCase):
    def test_dummy_jpeg_generation(self):
        payload = make_dummy_jpeg(frame_idx=1)
        self.assertTrue(payload.startswith(b"\xff\xd8"))
        arr = np.frombuffer(payload, dtype=np.uint8)
        decoded = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        self.assertIsNotNone(decoded)
        self.assertEqual(decoded.shape, (480, 640, 3))


def main() -> None:
    parser = argparse.ArgumentParser(description="Mock ESP32-S3 HTTP Keep-Alive Frame Client")
    parser.add_argument("--url", default="http://127.0.0.1:5000/frame", help="Server /frame endpoint URL")
    parser.add_argument("--source", default=None, help="Optional local image or video path (defaults to dummy VGA JPEG)")
    parser.add_argument("--count", type=int, default=30, help="Number of frames to send")
    parser.add_argument("--fps", type=float, default=10.0, help="Target send rate in FPS (0 for max speed)")
    parser.add_argument("--quality", type=int, default=80, help="JPEG encoding quality (1-100)")
    args = parser.parse_args()

    run_mock_stream(args.url, args.source, args.count, args.fps, args.quality)


if __name__ == "__main__":
    main()
