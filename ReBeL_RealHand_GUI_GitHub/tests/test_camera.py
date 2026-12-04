import importlib.util, tempfile, time, unittest, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from engine import CameraWorker

@unittest.skipUnless(importlib.util.find_spec('cv2') and importlib.util.find_spec('numpy'),'OpenCV unavailable')
class CameraTests(unittest.TestCase):
    def test_simulated_recording(self):
        frames=[];camera=CameraWorker('Overhead',-1,320,240,20,False,0,lambda n,f:frames.append(f),lambda *e:None)
        with tempfile.TemporaryDirectory() as root:
            folder=Path(root);camera.start();deadline=time.monotonic()+3
            while camera.cap is None and time.monotonic()<deadline:time.sleep(.02)
            self.assertIsNotNone(camera.cap)
            camera.begin_recording(folder/'overhead.mp4',time.monotonic());time.sleep(.35)
            camera.end_recording(folder/'overhead_timestamps.csv');camera.close()
            self.assertGreater(len(frames),2)
            self.assertGreater((folder/'overhead.mp4').stat().st_size,0)
            self.assertGreater(len((folder/'overhead_timestamps.csv').read_text().splitlines()),2)
