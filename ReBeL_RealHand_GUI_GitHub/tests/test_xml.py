import tempfile
import unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import import_igus_xml,save_sequence,load_sequence

LIMITS={"left_arm":[[-180,180]]*6,"right_arm":[[-180,180]]*6}
SAMPLE='''<?xml version="1.0" encoding="utf-8"?>
<Program>
<Header RobotName="igus Arm" RobotType="REBEL-6DOF-01" Software="iRC V14" />
<Joint Nr="1" Source="Numerical" a1="10" a2="-5" a3="30" a4="0" a5="5" a6="0" velPercent="35" acc="40" smooth="0" AbortCondition="false" Descr="Approach" />
<Wait Nr="2" Type="Time" Seconds="1.25" Descr="Settle" />
</Program>'''

class XmlTests(unittest.TestCase):
    def test_joint_and_wait_import(self):
        with tempfile.TemporaryDirectory() as root:
            source=Path(root)/"program.xml";source.write_text(SAMPLE,encoding="utf-8")
            points=import_igus_xml(source,"right_arm",LIMITS)
            self.assertEqual(len(points),2)
            self.assertEqual(points[0].devices["right_arm"],[10,-5,30,0,5,0])
            self.assertEqual(points[0].speed,35)
            self.assertTrue(points[0].needs_live_review)
            self.assertEqual(points[1].after,1.25)
            output=Path(root)/"sequence.json";save_sequence(output,points)
            self.assertEqual(load_sequence(output,LIMITS),points)
    def test_unsupported_command_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            source=Path(root)/"program.xml";source.write_text(SAMPLE.replace("</Program>",'<Linear Nr="3" x="0" /></Program>'),encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"Unsupported iRC command"):
                import_igus_xml(source,"left_arm",LIMITS)
    def test_conditional_wait_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            source=Path(root)/"program.xml";source.write_text(SAMPLE.replace('Type="Time"','Type="DIn"'),encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"conditional"):
                import_igus_xml(source,"left_arm",LIMITS)

if __name__=="__main__":unittest.main()
