import tempfile
import threading
import time
import unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import Device,Waypoint,load_sequence,save_sequence
from engine import SequenceRunner,new_run_folder

LIMITS={"left_arm":[[-180,180]]*6,"right_arm":[[-180,180]]*6}

class MockTests(unittest.TestCase):
    def test_roundtrip_and_partial_targets(self):
        points=[Waypoint("hand only",{"right_hand":[10,20,30,40,50,60]}),Waypoint("wait",{},after=.01)]
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/"sequence.json";save_sequence(path,points)
            self.assertEqual(load_sequence(path,LIMITS),points)
            self.assertNotEqual(new_run_folder(root,{}),new_run_folder(root,{}))
    def test_playback_and_stop(self):
        devices={n:Device(n,True) for n in ("left_arm","right_arm","left_hand","right_hand")}
        for device in devices.values():device.connect(None)
        devices["left_arm"].enable(True)
        events=[];runner=SequenceRunner(devices,LIMITS,lambda *v:events.append(v))
        points=[Waypoint("arm",{"left_arm":[5]*6},speed=10),Waypoint("hand",{"right_hand":[10]*6},hand_settle=.01)]
        runner.run(points);runner.thread.join(5)
        self.assertFalse(runner.running)
        self.assertEqual(devices["left_arm"].positions,[5]*6)
        self.assertEqual(devices["right_arm"].positions,[0]*6)
        self.assertEqual(devices["right_hand"].positions,[10]*6)
        self.assertTrue(any(e[0]=="done" for e in events))
        runner.run([Waypoint("wait",{},after=2)]);time.sleep(.05);runner.halt();runner.thread.join(2)
        self.assertTrue(any(e[0]=="error" for e in events))
    def test_limit_rejection(self):
        with self.assertRaises(ValueError):Waypoint(devices={"left_arm":[181]*6}).validate(LIMITS)

if __name__=="__main__":unittest.main()
