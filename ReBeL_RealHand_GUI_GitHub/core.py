"""Device adapters and versioned sequence model. No motion on import or connect."""
from __future__ import annotations
import copy
import json
import threading
import time
import sys
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field
from pathlib import Path

DEVICE_NAMES = ("left_arm", "right_arm", "left_hand", "right_hand")
DEFAULT_IP = {"left_arm": "192.168.3.11", "right_arm": "192.168.3.14"}
DEFAULT_CAN = {"left_hand": "PCAN_USBBUS1", "right_hand": "PCAN_USBBUS2"}
_APP_DIR = Path(__file__).resolve().parent
DEFAULT_SDK_PATHS = [str(_APP_DIR/"sdk"/"cri_lib"),str(_APP_DIR/"sdk"/"realhand"/"src")]
DEFAULT_POSES = {
    "left_hand": {"OPEN": [98]*6, "PREGRASP": [78,26,75,0,0,0], "GRASP": [38,26,46,0,0,0], "RELEASE": [100,12,100,0,0,0]},
    "right_hand": {"OPEN": [98]*6, "PREGRASP": [78,26,75,98,95,92], "GRASP": [62,26,50,100,100,100], "RELEASE": [100,12,100,100,100,100]},
}

@dataclass
class Waypoint:
    name: str = "Waypoint"
    devices: dict = field(default_factory=dict)
    speed: float = 10.0
    before: float = 0.0
    after: float = 0.0
    enabled: bool = True
    mode: str = "sequential"
    notes: str = ""
    hand_settle: float = 0.8
    needs_live_review: bool = False

    def validate(self, limits):
        if not 1 <= self.speed <= 100 or self.before < 0 or self.after < 0 or self.hand_settle < 0:
            raise ValueError("Invalid speed or wait time")
        if self.mode not in ("sequential", "concurrent"):
            raise ValueError("Invalid execution mode")
        for name, values in self.devices.items():
            if name not in DEVICE_NAMES or len(values) != 6:
                raise ValueError(f"Invalid target for {name}")
            for i, value in enumerate(values):
                low, high = (limits[name][i] if name.endswith("arm") else (0, 100))
                if not low <= float(value) <= high:
                    raise ValueError(f"{name} actuator {i+1}: {value} outside configured limits {low}..{high}")

def save_sequence(path, waypoints):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps({"schema_version": 1, "waypoints": [asdict(w) for w in waypoints]}, indent=2), encoding="utf-8")

def load_sequence(path, limits):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("schema_version") != 1 or not isinstance(data.get("waypoints"), list):
        raise ValueError("Unsupported sequence schema")
    result = [Waypoint(**item) for item in data["waypoints"]]
    for item in result: item.validate(limits)
    return result

def import_igus_xml(path, arm, limits):
    """Import the documented iRC Program/Joint/Wait subset, rejecting semantic loss."""
    if arm not in ("left_arm", "right_arm"):
        raise ValueError("Choose the destination arm")
    source = Path(path)
    if source.stat().st_size > 5_000_000:
        raise ValueError("XML program exceeds 5 MB")
    raw = source.read_bytes()
    if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise ValueError("DTD and entity declarations are not allowed")
    root = ET.fromstring(raw)
    if root.tag != "Program":
        raise ValueError("Expected an igus <Program> root")
    points = []
    for element in root:
        tag = element.tag
        if tag == "Header":
            continue
        number = element.get("Nr", str(len(points)+1))
        if tag == "Joint":
            if element.get("Source", "Numerical").lower() not in ("numerical", "constant"):
                raise ValueError(f"Joint {number} uses a variable target")
            if element.get("AbortCondition", "false").lower() not in ("false", "0"):
                raise ValueError(f"Joint {number} has an abort condition")
            try:
                values = [float(element.attrib[f"a{i}"]) for i in range(1,7)]
                speed = float(element.attrib.get("velPercent", "10"))
            except (KeyError, ValueError) as exc:
                raise ValueError(f"Joint {number} lacks six numeric axes or a valid speed") from exc
            notes = (f"Imported from {source.name}, iRC joint {number}. "
                     f"XML acceleration={element.get('acc','unspecified')}, smoothing={element.get('smooth','unspecified')}; "
                     "these settings are not reproduced by this executor. Review the path before live use.")
            point = Waypoint(name=element.get("Descr") or f"Joint {number}", devices={arm:values},
                             speed=speed, notes=notes, needs_live_review=True)
        elif tag == "Wait":
            if element.get("Type", "Time").lower() != "time":
                raise ValueError(f"Wait {number} is conditional")
            try: seconds = float(element.attrib["Seconds"])
            except (KeyError, ValueError) as exc:
                raise ValueError(f"Wait {number} lacks numeric Seconds") from exc
            point = Waypoint(name=element.get("Descr") or f"Wait {number}", after=seconds,
                             notes=f"Imported timed wait from {source.name}")
        else:
            raise ValueError(f"Unsupported iRC command <{tag}> at Nr={number}; no waypoints imported")
        point.validate(limits)
        points.append(point)
    if not points:
        raise ValueError("No supported Joint or Wait commands found")
    return points

class Device:
    def __init__(self, name, mock=False, sdk_paths=None):
        self.name, self.mock = name, mock
        configured_paths=DEFAULT_SDK_PATHS if sdk_paths is None else sdk_paths
        self.sdk_paths=[str((Path(path) if Path(path).is_absolute() else _APP_DIR/Path(path)).resolve()) for path in configured_paths]
        self.lock = threading.RLock()
        self.connected = False
        self.enabled = False
        self.reference = "unknown"
        self.fault = "none"
        self.positions = [0.0]*6 if name.endswith("arm") else [98.0]*6
        self.measured = name.endswith("arm") or mock
        self.last_command = self.positions[:]
        self.obj = None

    def connect(self, address):
        with self.lock:
            if self.connected: return
            if self.mock:
                self.connected = True
                self.reference = "SIMULATED" if self.name.endswith("arm") else "n/a"
                return
            for sdk_path in self.sdk_paths:
                if Path(sdk_path).is_dir() and sdk_path not in sys.path:sys.path.insert(0,sdk_path)
            if self.name.endswith("arm"):
                from cri_lib import CRIController
                obj = CRIController()
                host, port = address
                try:
                    if not obj.connect(host, int(port)):
                        raise RuntimeError("CRI connect returned false")
                    self.obj = obj
                    self.connected = True
                    # iRC starts streaming STATUS asynchronously. The standalone
                    # lab scripts allow the stream to settle before requesting
                    # reference information; doing this immediately can leave
                    # robot_state incomplete on a cold connection.
                    time.sleep(2.0)
                    obj.get_referencing_info()
                    self.reference = obj.robot_state.referencing_state.global_state.name
                    self.read()
                except BaseException:
                    self.connected = False;self.obj = None
                    try:obj.close()
                    except Exception:pass
                    raise
            else:
                from realhand import O6
                side = self.name.split("_")[0]
                self.obj = O6(side=side, interface_name=address, interface_type="pcan")
                self.connected = True
                self.reference = "n/a"
                # Do not perform a blocking angle read during connection. The
                # known-good standalone O6 scripts construct the object first
                # and issue commands afterward; some PCAN adapters do not
                # provide immediate feedback and would otherwise make the GUI
                # appear stuck on Connect.
                self.measured = False

    def disconnect(self):
        with self.lock:
            if self.obj:
                try:
                    if self.name.endswith("arm") and self.enabled: self.obj.disable()
                finally:
                    self.obj.close()
            self.obj = None
            self.connected = self.enabled = False

    def enable(self, value):
        with self.lock:
            if not self.connected or not self.name.endswith("arm"): raise RuntimeError("Arm disconnected")
            if value:
                if self.reference != "REFERENCED" and not self.mock: raise RuntimeError("Arm is not referenced")
                if not self.mock:
                    if not self.obj.set_active_control(True) or not self.obj.enable() or not self.obj.wait_for_kinematics_ready(10):
                        raise RuntimeError("CRI enable or kinematics readiness failed")
            elif not self.mock:
                self.obj.disable()
            self.enabled = value

    def read(self):
        with self.lock:
            if not self.connected: raise RuntimeError(f"{self.name} disconnected")
            if self.mock: return self.positions[:]
            if self.name.endswith("arm"):
                state = self.obj.robot_state
                self.positions = [float(getattr(state.joints_current, f"A{i}")) for i in range(1,7)]
                self.fault = str(state.combined_axes_error)
                self.measured = True
            else:
                # O6 SDK's blocking read returns AngleData with an O6Angle.
                self.positions = [float(x) for x in self.obj.angle.get_blocking().angles.to_list()]
                self.measured = True
            return self.positions[:]

    def move(self, values, speed, timeout, limits, stop):
        with self.lock:
            if stop.is_set(): raise RuntimeError("Motion stopped")
            if not self.connected: raise RuntimeError(f"{self.name} disconnected")
            Waypoint(devices={self.name: values}, speed=speed).validate(limits)
            if self.name.endswith("arm"):
                if not self.enabled: raise RuntimeError(f"{self.name} not enabled")
                if self.reference != "REFERENCED" and not self.mock: raise RuntimeError("Arm not referenced")
                if not self.mock:
                    fault = str(self.obj.robot_state.combined_axes_error).replace("_", "").replace(" ", "").lower()
                    if fault not in ("noerror", "none"):
                        raise RuntimeError(f"{self.name} fault: {self.obj.robot_state.combined_axes_error}")
                if self.mock:
                    start = self.positions[:]
                    duration = max(0.35, max(abs(a-b) for a,b in zip(start,values))*100/max(speed,1)/90)
                    began = time.monotonic()
                    while True:
                        elapsed = time.monotonic()-began
                        fraction = min(1.0, elapsed/duration)
                        self.positions = [a+(b-a)*fraction for a,b in zip(start,values)]
                        if fraction >= 1.0: break
                        if stop.wait(0.02): raise RuntimeError("Motion stopped")
                    self.positions = list(map(float, values))
                else:
                    ok = self.obj.move_joints(*values, 0.0, 0.0, 0.0, velocity=float(speed),
                                              wait_move_finished=True, move_finished_timeout=float(timeout))
                    if not ok: raise RuntimeError(f"{self.name} CRI move failed or timed out")
                    actual = self.read()
                    if max(abs(a-b) for a,b in zip(actual, values)) > 2.0:
                        raise RuntimeError(f"{self.name} feedback differs from target")
            else:
                if self.mock: self.positions = list(map(float,values))
                else: self.obj.angle.set_angles(list(map(float,values)))
                self.last_command = list(map(float,values))
                if not self.mock:
                    try: self.read()
                    except Exception: self.measured = False

    def cartesian_move(self, motion, axis, delta, speed, timeout, stop):
        with self.lock:
            if stop.is_set(): raise RuntimeError("Motion stopped")
            if not self.connected: raise RuntimeError(f"{self.name} disconnected")
            if not self.name.endswith("arm"): raise RuntimeError("Cartesian motion requires an arm")
            if not self.enabled: raise RuntimeError(f"{self.name} not enabled")
            if self.reference != "REFERENCED" and not self.mock: raise RuntimeError("Arm not referenced")
            if self.mock: return
            fault = str(self.obj.robot_state.combined_axes_error).replace("_", "").replace(" ", "").lower()
            if fault not in ("noerror", "none"):
                raise RuntimeError(f"{self.name} fault: {self.obj.robot_state.combined_axes_error}")
            values = [0.0] * 9
            values[axis] = float(delta)
            kwargs = dict(velocity=float(speed), frame="#base", wait_move_finished=True,
                          move_finished_timeout=float(timeout))
            from cri_lib import MotionType
            if motion == "Base":
                self.obj.set_motion_type(MotionType.CartBase)
                ok = self.obj.move_base_relative(*values, **kwargs)
            elif motion == "Tool":
                self.obj.set_motion_type(MotionType.CartTool)
                ok = self.obj.move_tool_relative(*values, **kwargs)
            else:
                raise RuntimeError(f"Unsupported Cartesian motion type: {motion}")
            if not ok: raise RuntimeError(f"{self.name} {motion} Cartesian move failed or timed out")

    def start_jog(self, motion, axis, direction, speed):
        with self.lock:
            if not self.connected: raise RuntimeError(f"{self.name} disconnected")
            if not self.name.endswith("arm"): raise RuntimeError("Continuous jogging requires an arm")
            if not self.enabled: raise RuntimeError(f"{self.name} not enabled")
            if self.reference != "REFERENCED" and not self.mock: raise RuntimeError("Arm not referenced")
            if self.mock: return
            fault = str(self.obj.robot_state.combined_axes_error).replace("_", "").replace(" ", "").lower()
            if fault not in ("noerror", "none"):
                raise RuntimeError(f"{self.name} fault: {self.obj.robot_state.combined_axes_error}")
            from cri_lib import MotionType
            motion_type = {"Joint": MotionType.Joint, "Base": MotionType.CartBase, "Tool": MotionType.CartTool}.get(motion)
            if motion_type is None: raise RuntimeError(f"Unsupported jog motion type: {motion}")
            self.obj.set_motion_type(motion_type)
            speeds = [0.0] * 9
            speeds[axis] = float(direction) * float(speed)
            self.obj.set_jog_values(*speeds)
            self.obj.start_jog()

    def stop_jog(self):
        with self.lock:
            if self.obj and self.name.endswith("arm") and not self.mock:
                self.obj.stop_jog()

    def stop_motion(self):
        # Verified CRI-Python-Lib method; it can interrupt an active move.
        if self.obj and self.name.endswith("arm"):
            self.obj.stop_move()

