"""Offscreen Qt workflow tests; no physical devices or camera are accessed."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QGroupBox, QMessageBox, QPushButton
import main
from core import Waypoint

class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.config_patch=patch.object(main,"CONFIG",Path(self.temp.name)/"config.json")
        self.config_patch.start()
        self.window=main.Window();self.window.show();self.app.processEvents()
        self.window.experiment["output_directory"].setText(self.temp.name)

    def tearDown(self):
        self.window.stop_all()
        self.wait_for(lambda:not self.window.runner.running and not self.window.launching and not self.window.pending,5)
        self.window.close();self.app.processEvents()
        self.config_patch.stop();self.temp.cleanup()

    def wait_for(self,predicate,timeout=3):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            self.app.processEvents()
            if predicate():return True
            time.sleep(.02)
        return False

    def click(self,label,within=None):
        parent=within or self.window
        matches=[w for w in parent.findChildren(QPushButton) if w.text()==label]
        self.assertTrue(matches,f"Button missing: {label}")
        matches[0].click();self.app.processEvents()

    def test_mock_controls_editor_save_and_mode_switch(self):
        self.click("Connect all")
        self.assertTrue(self.wait_for(lambda:all(d.connected for d in self.window.devices.values())))
        for side in ("left","right"):self.window.enable_arm(f"{side}_arm",True)
        self.assertTrue(self.wait_for(lambda:all(self.window.devices[f"{s}_arm"].enabled for s in ("left","right"))))
        arm_group=next(g for g in self.window.findChildren(QGroupBox) if g.title()=="Left arm joints")
        self.click("+",arm_group)
        self.assertTrue(self.wait_for(lambda:self.window.devices["left_arm"].positions[0]>0.1))
        self.assertTrue(self.wait_for(lambda:self.window.devices["left_arm"].positions[0]>=1,3))
        self.assertTrue(self.wait_for(lambda:"1.00" in self.window.arm_controls["left_arm"][1][0].text()))
        self.window.hand_controls["right_hand"][0][0].setValue(45)
        self.assertTrue(self.wait_for(lambda:self.window.devices["right_hand"].positions[0]==45))
        QTimer.singleShot(50,lambda:QApplication.activeModalWidget().button(QMessageBox.Ok).click())
        self.click("Record current position")
        self.assertEqual(len(self.window.waypoints),1)
        self.assertEqual(self.window.waypoints[0].devices["left_arm"][0],1)
        self.window.table.selectRow(0);self.click("Duplicate")
        self.assertEqual(len(self.window.waypoints),2)
        self.window.table.selectRow(1);self.click("↑")
        self.assertEqual(self.window.table.currentRow(),0)
        QTimer.singleShot(50,lambda:QApplication.activeModalWidget().button(QMessageBox.Ok).click())
        self.click("Edit")
        self.window.table.selectRow(0);self.click("Delete")
        self.assertEqual(len(self.window.waypoints),1)
        path=Path(self.temp.name)/"example.json";self.window.path=str(path);self.click("Save")
        self.assertTrue(path.exists());self.click("New");self.assertEqual(len(self.window.waypoints),0)
        with patch.object(main.QFileDialog,"getOpenFileName",return_value=(str(path),"JSON")):
            self.click("Open")
        self.assertEqual(len(self.window.waypoints),1)
        self.click("Disconnect all")
        self.assertTrue(self.wait_for(lambda:not any(d.connected for d in self.window.devices.values())))
        self.window.mode.setCurrentIndex(1);self.app.processEvents();self.assertFalse(self.window.mock)
        self.window.mode.setCurrentIndex(0);self.app.processEvents();self.assertTrue(self.window.mock)

    def test_simulated_cameras_automatic_recording_and_playback(self):
        self.click("Connect all")
        self.assertTrue(self.wait_for(lambda:all(d.connected for d in self.window.devices.values())))
        self.window.enable_arm("left_arm",True)
        self.assertTrue(self.wait_for(lambda:self.window.devices["left_arm"].enabled))
        for camera_name in ("Overhead","Side"):
            widgets=self.window.camera_widgets[camera_name]
            widgets[2].setCurrentText("640x480");widgets[3].setValue(15)
            self.window.connect_camera(camera_name)
        self.assertTrue(self.wait_for(lambda:all(c.cap is not None for c in self.window.cameras.values()),5))
        self.assertTrue(self.wait_for(lambda:all(c.frames>1 for c in self.window.cameras.values()),5))
        self.window.waypoints=[Waypoint("lift",{"left_arm":[2,0,0,0,0,0]},speed=100),
                               Waypoint("close",{"right_hand":[50]*6},speed=100,hand_settle=.1),
                               Waypoint("wait",{},after=.1)]
        self.window.refresh_table()
        self.window.countdown.setValue(0);self.window.pre_roll.setValue(.1);self.window.post_roll.setValue(.1)
        with patch.object(main.QMessageBox,"question",return_value=QMessageBox.Yes):
            self.click("Run & record")
        self.assertTrue(self.wait_for(lambda:self.window.run_folder is None and not self.window.runner.running and not self.window.launching,10))
        self.assertEqual(self.window.devices["left_arm"].positions[0],2)
        self.assertEqual(self.window.devices["right_hand"].positions,[50]*6)
        self.assertEqual(self.window.progress.value(),3)
        folders=list(Path(self.temp.name).glob("*/experiment.json"));self.assertEqual(len(folders),1)
        folder=folders[0].parent
        for suffix in ("_topcam.mp4","_frontcam.mp4"):
            video=next(folder.glob(f"*{suffix}"));self.assertGreater(video.stat().st_size,100)
            timestamps=video.with_name(video.stem+"_timestamps.csv");self.assertGreater(len(timestamps.read_text().splitlines()),2)
        self.assertTrue((folder/"sequence.json").exists())
        self.assertTrue((folder/"execution.log").exists())

    def test_xml_buttons_manual_recording_and_misc_controls(self):
        self.click("Connect all")
        self.assertTrue(self.wait_for(lambda:all(d.connected for d in self.window.devices.values())))
        self.window.enable_arm("left_arm",True)
        self.assertTrue(self.wait_for(lambda:self.window.devices["left_arm"].enabled))
        source=Path(self.temp.name)/"sample.xml"
        source.write_text('<Program><Header/><Joint Nr="1" a1="2" a2="0" a3="0" a4="0" a5="0" a6="0" velPercent="20"/><Wait Nr="2" Seconds="0.1"/></Program>',encoding="utf-8")
        with patch.object(main.QFileDialog,"getOpenFileName",return_value=(str(source),"XML")),patch.object(main.QInputDialog,"getItem",return_value=("left_arm",True)):
            self.click("Import igus XML")
        self.assertEqual(len(self.window.waypoints),2)
        self.assertTrue(self.window.waypoints[0].needs_live_review)
        self.window.table.selectRow(0)
        self.click("Update from hardware")
        self.assertTrue(self.wait_for(lambda:self.window.waypoints[0].devices["left_arm"]==[0]*6))
        QTimer.singleShot(50,lambda:QApplication.activeModalWidget().button(QMessageBox.Ok).click())
        self.click("Insert")
        self.assertEqual(len(self.window.waypoints),3)
        sequence=Path(self.temp.name)/"saved_as.json"
        with patch.object(main.QFileDialog,"getSaveFileName",return_value=(str(sequence),"JSON")):
            self.click("Save As")
        self.assertTrue(sequence.exists())
        self.click("Pause between waypoints");self.assertTrue(self.window.runner.pause.is_set())
        self.click("Resume");self.assertFalse(self.window.runner.pause.is_set())
        self.click("Capture current as home");self.assertIn("left_arm",self.window.config["home"])
        widgets=self.window.camera_widgets["Overhead"];widgets[2].setCurrentText("640x480");widgets[3].setValue(15)
        self.window.connect_camera("Overhead")
        self.assertTrue(self.wait_for(lambda:self.window.cameras["Overhead"].cap is not None))
        self.click("Start recording")
        self.assertIsNotNone(self.window.run_folder)
        self.assertTrue(self.wait_for(lambda:self.window.cameras["Overhead"].frames>2))
        self.click("Stop recording")
        self.assertIsNone(self.window.run_folder)
        self.window.disconnect_camera("Overhead")
        self.assertNotIn("Overhead",self.window.cameras)
        self.click("■ STOP ALL MOTION")
        self.assertTrue(self.window.runner.stop.is_set())

    def test_manual_mock_motion_stops(self):
        self.window.connect_device("left_arm")
        self.assertTrue(self.wait_for(lambda:self.window.devices["left_arm"].connected))
        self.window.enable_arm("left_arm",True)
        self.assertTrue(self.wait_for(lambda:self.window.devices["left_arm"].enabled))
        self.window.arm_controls["left_arm"][0][0].setValue(90)
        group=next(g for g in self.window.findChildren(QGroupBox) if g.title()=="Left arm joints")
        self.click("Move to entered",group)
        self.assertTrue(self.wait_for(lambda:self.window.devices["left_arm"].positions[0]>0))
        self.click("■ STOP ALL MOTION")
        self.assertTrue(self.wait_for(lambda:"left_arm" not in self.window.pending))
        self.assertLess(self.window.devices["left_arm"].positions[0],90)

if __name__=="__main__":unittest.main()
