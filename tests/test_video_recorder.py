import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from server.server import VideoClipRecorder


class TestVideoClipRecorder(unittest.TestCase):
    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.recorder = VideoClipRecorder(
            rec_dir=self.test_dir,
            clip_duration=5.0,
            fps=10,
        )

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_single_5s_clip_completion(self):
        """Simulate frames arriving over 5.1 seconds and check that a 5-second video is created."""
        frame = np.full((100, 100, 3), 128, dtype=np.uint8)
        start_time = 1000.0

        # Simulate 12 frames arriving across 5.1 seconds (spaced ~0.4s apart)
        for i in range(13):
            t = start_time + (i * 0.4)  # 0.0s up to 4.8s
            self.recorder.add_frame(frame, timestamp=t)

        # Trigger rollover at 5.2s
        self.recorder.add_frame(frame, timestamp=start_time + 5.2)

        files = sorted(os.listdir(self.test_dir))
        self.assertGreaterEqual(len(files), 1, "At least one video file should be saved")

        saved_path = os.path.join(self.test_dir, files[0])
        cap = cv2.VideoCapture(saved_path)
        fps = cap.get(cv2.CAP_PROP_FPS)
        frame_count = cap.get(cv2.CAP_PROP_FRAME_COUNT)
        cap.release()

        self.assertEqual(fps, 10.0)
        self.assertEqual(frame_count, 50.0)
        duration = frame_count / fps
        self.assertAlmostEqual(duration, 5.0, places=2)

    def test_idle_finalizes_to_5s(self):
        """When an event ends early, finalize() should produce a complete 5-second video."""
        frame = np.full((100, 100, 3), 200, dtype=np.uint8)
        start_time = 2000.0

        # Add 3 frames over 1 second
        self.recorder.add_frame(frame, timestamp=start_time)
        self.recorder.add_frame(frame, timestamp=start_time + 0.5)
        self.recorder.add_frame(frame, timestamp=start_time + 1.0)

        # Finalize (simulating stream going idle)
        self.recorder.finalize()

        files = sorted(os.listdir(self.test_dir))
        self.assertEqual(len(files), 1)

        saved_path = os.path.join(self.test_dir, files[0])
        cap = cv2.VideoCapture(saved_path)
        fps = cap.get(cv2.CAP_PROP_FPS)
        frame_count = cap.get(cv2.CAP_PROP_FRAME_COUNT)
        cap.release()

        self.assertEqual(fps, 10.0)
        self.assertEqual(frame_count, 50.0)
        duration = frame_count / fps
        self.assertAlmostEqual(duration, 5.0, places=2)


if __name__ == "__main__":
    unittest.main()
