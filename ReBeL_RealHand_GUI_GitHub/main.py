"""Dual Arm Studio. Launches in simulation; live mode requires explicit selection."""
import copy
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QApplication,QCheckBox,QComboBox,QDoubleSpinBox,QFileDialog,QFormLayout,
    QGridLayout,QGroupBox,QHBoxLayout,QInputDialog,QLabel,QLineEdit,QMainWindow,QMessageBox,QPlainTextEdit,
    QProgressBar,QPushButton,QScrollArea,QSlider,QSpinBox,QSplitter,QTabWidget,QTableWidget,QTableWidgetItem,
    QVBoxLayout,QWidget)
from core import Device,Waypoint,DEVICE_NAMES,DEFAULT_IP,DEFAULT_CAN,DEFAULT_POSES,load_sequence,save_sequence,import_igus_xml
from engine import SequenceRunner,CameraWorker,new_run_folder,recording_stem

ROOT=Path(__file__).resolve().parent
CONFIG=ROOT/"config.json"
LIBRARY=ROOT/"sequences"
LIBRARY.mkdir(exist_ok=True)
ACTUATORS=("Thumb flex","Thumb abduction","Index","Middle","Ring","Pinky")

class Bridge(QObject):
    event=Signal(str,object)
    frame=Signal(str,object)

def button(text,callback):
    widget=QPushButton(text);widget.clicked.connect(callback);return widget

def repeat_button(text,callback):
    widget=button(text,callback);widget.setAutoRepeat(True);widget.setAutoRepeatDelay(350);widget.setAutoRepeatInterval(450)
    return widget

def hold_button(text,on_press,on_release):
    widget=QPushButton(text);widget.pressed.connect(on_press);widget.released.connect(on_release)
    return widget

class Window(QMainWindow):
    def __init__(self):
        super().__init__();self.setWindowTitle("Dual Arm Studio")
        available=QApplication.primaryScreen().availableGeometry()
        self.resize(min(1450,available.width()),min(880,available.height()))
        self.bridge=Bridge();self.bridge.event.connect(self.on_event);self.bridge.frame.connect(self.on_frame)
        self.pool=ThreadPoolExecutor(max_workers=8);self.config=self.read_config()
        self.mock=True;self.devices={n:Device(n,True,self.config.get("sdk_paths")) for n in DEVICE_NAMES}
        self.limits={n:self.config.get("limits",{}).get(n,[[-180,180]]*6) for n in ("left_arm","right_arm")}
        self.runner=SequenceRunner(self.devices,self.limits,self.emit)
        self.waypoints=[];self.path=None;self.cameras={};self.run_folder=None;self.recording_files={}
        self.pending=set();self.pending_targets={};self.manual_stops={};self.hold_active={};self.launch_cancel=threading.Event();self.launching=False;self.run_started=None
        self.device_widgets={};self.arm_controls={};self.hand_controls={};self.camera_widgets={}
        self.build();self.refresh_table()
        self.last_live_poll=0.0
        self.timer=QTimer(self);self.timer.timeout.connect(self.refresh_status);self.timer.start(100)

    def read_config(self):
        try:return json.loads(CONFIG.read_text(encoding="utf-8"))
        except Exception:return {}
    def arm_limits_verified(self,name):
        verified=self.config.get("limits_verified",False)
        if isinstance(verified,dict):return bool(verified.get(name,False))
        return bool(verified)
    def emit(self,kind,value):self.bridge.event.emit(kind,value)
    def async_call(self,fn,description="Task"):
        def work():
            try:return fn()
            except Exception as exc:self.emit("error",f"{description}: {exc}")
        return self.pool.submit(work)
    def log(self,message):
        stamp=time.strftime("%H:%M:%S");self.events.appendPlainText(f"[{stamp}] {message}")
        if self.run_folder:
            with (self.run_folder/"execution.log").open("a",encoding="utf-8") as fh:fh.write(f"[{time.monotonic():.6f}] [{stamp}] {message}\n")

    def build(self):
        body=QWidget();self.setCentralWidget(body);outer=QVBoxLayout(body)
        top=QHBoxLayout();self.mode=QComboBox();self.mode.addItems(("SIMULATION","LIVE HARDWARE"));self.mode.currentIndexChanged.connect(self.change_mode)
        top.addWidget(QLabel("Mode"));top.addWidget(self.mode);top.addWidget(button("Connect all",self.connect_all));top.addWidget(button("Disconnect all",self.disconnect_all))
        stop=button("■ STOP ALL MOTION",self.stop_all);stop.setObjectName("stop");top.addWidget(stop);outer.addLayout(top)
        self.tabs=QTabWidget();outer.addWidget(self.tabs,1)
        self.connections_tab();self.control_tab();self.camera_tab();self.sequence_tab();self.playback_tab()
        self.events=QPlainTextEdit();self.events.setReadOnly(True);self.events.setMaximumHeight(85);outer.addWidget(QLabel("System status and event log"));outer.addWidget(self.events)
        self.setStyleSheet("QWidget{background:#171c26;color:#e5eaf3;font-size:12px}QGroupBox{border:1px solid #455267;border-radius:6px;margin-top:7px;padding:9px}QPushButton{background:#314158;border:1px solid #617189;border-radius:4px;padding:5px}QPushButton:hover{background:#48617c}QLineEdit,QSpinBox,QDoubleSpinBox,QComboBox,QPlainTextEdit,QTableWidget{background:#202a38;border:1px solid #56647a;padding:3px}QTabBar::tab{background:#273345;padding:8px}QTabBar::tab:selected{background:#41638a}QPushButton#stop{background:#a92c38;font-weight:bold;padding:8px}")
        self.log("Simulation mode. Live hardware is never connected automatically.")

    def connections_tab(self):
        page=QWidget();grid=QGridLayout(page)
        for row,name in enumerate(DEVICE_NAMES):
            box=QGroupBox(name.replace("_"," ").title());form=QFormLayout(box)
            address=QLineEdit(self.config.get("addresses",{}).get(name,DEFAULT_IP.get(name,DEFAULT_CAN.get(name,""))))
            form.addRow("IP" if name.endswith("arm") else "PCAN adapter",address)
            port=None
            if name.endswith("arm"):
                port=QSpinBox();port.setRange(1,65535);port.setValue(self.config.get("ports",{}).get(name,3920));form.addRow("Port",port)
            status=QLabel("Disconnected");form.addRow("Status",status)
            rowbox=QHBoxLayout();rowbox.addWidget(button("Connect",lambda _,n=name:self.connect_device(n)))
            rowbox.addWidget(button("Disconnect",lambda _,n=name:self.disconnect_device(n)))
            if name.endswith("arm"):
                rowbox.addWidget(button("Enable",lambda _,n=name:self.enable_arm(n,True)))
                rowbox.addWidget(button("Disable",lambda _,n=name:self.enable_arm(n,False)))
            form.addRow(rowbox);grid.addWidget(box,row//2,row%2)
            self.device_widgets[name]=(address,port,status)
        self.tabs.addTab(page,"Connections")

    def control_tab(self):
        page=QWidget();layout=QHBoxLayout(page);split=QSplitter(Qt.Horizontal);layout.addWidget(split)
        for side in ("left","right"):
            scroll=QScrollArea();scroll.setWidgetResizable(True);inner=QWidget();v=QVBoxLayout(inner)
            arm=f"{side}_arm";hand=f"{side}_hand"
            motion=QComboBox();motion.addItems(("Joint","Base","Tool"))
            motion_group=QGroupBox(f"{side.title()} arm motion");mg=QHBoxLayout(motion_group)
            mg.addWidget(QLabel("Motion type"));mg.addWidget(motion)
            group=QGroupBox(f"{side.title()} arm joints");g=QGridLayout(group)
            increment=QComboBox();increment.addItems(("0.1","0.5","1","5","10"));increment.setCurrentText("1")
            speed=QSpinBox();speed.setRange(1,100);speed.setValue(10)
            mg.addWidget(QLabel("Joint step °"));mg.addWidget(increment);mg.addWidget(QLabel("Speed %"));mg.addWidget(speed);mg.addStretch()
            targets=[];measures=[]
            for i in range(6):
                label=QLabel("—");target=QDoubleSpinBox();target.setRange(-360,360);target.setDecimals(2)
                g.addWidget(QLabel(f"A{i+1}"),i,0);g.addWidget(label,i,1)
                g.addWidget(hold_button("−",lambda n=arm,j=i,inc=increment,s=speed:self.start_hold_jog(n,"Joint",j,-1,s.value()),lambda n=arm:self.stop_hold_jog(n)),i,2)
                g.addWidget(hold_button("+",lambda n=arm,j=i,inc=increment,s=speed:self.start_hold_jog(n,"Joint",j,1,s.value()),lambda n=arm:self.stop_hold_jog(n)),i,3)
                g.addWidget(target,i,4);targets.append(target);measures.append(label)
            g.addWidget(button("Move to entered",lambda _,n=arm,t=targets,s=speed:self.manual_move(n,[x.value() for x in t],s.value())),6,0,1,3)
            g.addWidget(button("Copy measured",lambda _,n=arm,t=targets:self.copy_positions(n,t)),6,3,1,2)
            g.addWidget(button("Stop arm",self.stop_all),7,0,1,5)
            v.addWidget(motion_group);v.addWidget(group)
            cart_group=QGroupBox(f"{side.title()} Cartesian jog (Base/Tool)");cg=QGridLayout(cart_group)
            cart_step=QDoubleSpinBox();cart_step.setRange(0.1,50.0);cart_step.setDecimals(1);cart_step.setValue(1.0)
            cg.addWidget(QLabel("Step (mm / deg)"),0,0);cg.addWidget(cart_step,0,1)
            for row,(axis,label) in enumerate(((0,"X"),(1,"Y"),(2,"Z"),(3,"A"),(4,"B"),(5,"C")),1):
                cg.addWidget(QLabel(label),row,0)
                cg.addWidget(hold_button(f"{label} −",lambda n=arm,m=motion,a=axis:self.start_hold_jog(n,m.currentText(),a,-1,speed.value()),lambda n=arm:self.stop_hold_jog(n)),row,1)
                cg.addWidget(hold_button(f"{label} +",lambda n=arm,m=motion,a=axis:self.start_hold_jog(n,m.currentText(),a,1,speed.value()),lambda n=arm:self.stop_hold_jog(n)),row,2)
            v.addWidget(cart_group)
            self.arm_controls[arm]=(targets,measures,motion,cart_step,group,cart_group)
            motion.currentTextChanged.connect(lambda value,n=arm:self.update_motion_controls(n,value))
            self.update_motion_controls(arm,motion.currentText())
            hg=QGroupBox(f"{side.title()} O6 hand");h=QGridLayout(hg);hinc=QComboBox();hinc.addItems(("1","5","10"));h.addWidget(QLabel("Step"),0,0);h.addWidget(hinc,0,1)
            sliders=[];values=[];feedback=[]
            send_timer=QTimer(self);send_timer.setSingleShot(True);send_timer.setInterval(120)
            send_timer.timeout.connect(lambda n=hand,nums=values:self.hand_move(n,[x.value() for x in nums],0))
            for i,label in enumerate(ACTUATORS):
                slider=QSlider(Qt.Horizontal);slider.setRange(0,100);slider.setValue(98)
                number=QSpinBox();number.setRange(0,100);number.setValue(98)
                measured=QLabel("—")
                slider.valueChanged.connect(number.setValue);number.valueChanged.connect(slider.setValue)
                slider.valueChanged.connect(lambda _,timer=send_timer:timer.start())
                h.addWidget(QLabel(label),i+1,0);h.addWidget(repeat_button("−",lambda n=number,step=hinc:n.setValue(n.value()-int(step.currentText()))),i+1,1)
                h.addWidget(slider,i+1,2);h.addWidget(repeat_button("+",lambda n=number,step=hinc:n.setValue(n.value()+int(step.currentText()))),i+1,3)
                h.addWidget(number,i+1,4);h.addWidget(measured,i+1,5)
                sliders.append(slider);values.append(number);feedback.append(measured)
            poses=QComboBox();self.update_pose_box(hand,poses)
            h.addWidget(poses,7,0,1,2);h.addWidget(button("Apply pose",lambda _,n=hand,p=poses:self.apply_pose(n,p.currentText())),7,2,1,2)
            h.addWidget(button("Save/edit pose",lambda _,n=hand,p=poses,nums=values:self.save_pose(n,p,nums)),8,0,1,2)
            h.addWidget(button("Rename pose",lambda _,n=hand,p=poses:self.rename_pose(n,p)),8,2,1,2)
            h.addWidget(button("Delete pose",lambda _,n=hand,p=poses:self.delete_pose(n,p)),8,4,1,2)
            v.addWidget(hg);v.addStretch();scroll.setWidget(inner);split.addWidget(scroll)
            self.hand_controls[hand]=(values,feedback,poses)
        self.tabs.addTab(page,"Arm and hand controls")

    def camera_tab(self):
        page=QWidget();layout=QHBoxLayout(page)
        for name,default_index in (("Overhead",0),("Side",1)):
            group=QGroupBox(f"{name} camera");v=QVBoxLayout(group)
            saved=self.config.get("cameras",{}).get(name,{})
            preview=QLabel("Disconnected");preview.setAlignment(Qt.AlignCenter);preview.setMinimumSize(240,140);v.addWidget(preview,1)
            form=QFormLayout();index=QSpinBox();index.setRange(-1,20);index.setSpecialValueText("Simulated camera");index.setValue(saved.get("index",-1))
            resolution=QComboBox();resolution.addItems(("1280x720","640x480","1920x1080"));resolution.setCurrentText(saved.get("resolution","1280x720"))
            fps=QSpinBox();fps.setRange(1,120);fps.setValue(saved.get("fps",60))
            mirror=QCheckBox("Mirror");mirror.setChecked(saved.get("mirror",False));rotation=QComboBox();rotation.addItems(("0","90","180","270"));rotation.setCurrentText(str(saved.get("rotation",0)))
            zoom=QSpinBox();zoom.setRange(0,500);zoom.setValue(saved.get("zoom",0))
            exposure=QSpinBox();exposure.setRange(-13,0);exposure.setValue(saved.get("exposure",-6))
            brightness=QSpinBox();brightness.setRange(0,255);brightness.setValue(saved.get("brightness",128))
            recording_role=QComboBox();recording_role.addItems(("topcam","frontcam"));recording_role.setCurrentText(saved.get("recording_role","topcam" if name=="Overhead" else "frontcam"))
            for label,widget in (("Device index",index),("Resolution",resolution),("Requested FPS",fps),("Mirror",mirror),("Rotation",rotation)):form.addRow(label,widget)
            for label,widget in (("Zoom (on reconnect)",zoom),("Exposure (on reconnect)",exposure),("Brightness (on reconnect)",brightness)):form.addRow(label,widget)
            form.addRow("Recording filename",recording_role)
            v.addLayout(form);status=QLabel("Disconnected");v.addWidget(status)
            row=QHBoxLayout();row.addWidget(button("Connect",lambda _,n=name:self.connect_camera(n)));row.addWidget(button("Disconnect",lambda _,n=name:self.disconnect_camera(n)));v.addLayout(row)
            layout.addWidget(group);self.camera_widgets[name]=(preview,index,resolution,fps,mirror,rotation,status,zoom,exposure,brightness,recording_role)
        self.tabs.addTab(page,"Cameras")

    def sequence_tab(self):
        page=QWidget();v=QVBoxLayout(page);row=QGridLayout()
        actions=(("New",self.new_sequence),("Open",self.open_sequence),("Import igus XML",self.import_xml),("Save",self.save_sequence),("Save As",self.save_as),("Record current position",self.record_current),("Insert",self.insert_waypoint),("Edit",self.edit_waypoint),("Update from hardware",self.update_from_hardware),("Duplicate",self.duplicate_waypoint),("Delete",self.delete_waypoint),("↑",lambda:self.reorder(-1)),("↓",lambda:self.reorder(1)))
        for index,(label,fn) in enumerate(actions):row.addWidget(button(label,fn),index//7,index%7)
        v.addLayout(row);self.table=QTableWidget(0,8);self.table.setHorizontalHeaderLabels(("#","Enabled","Name","Devices","Speed %","Before s","After s","Mode"));self.table.horizontalHeader().setStretchLastSection(True);v.addWidget(self.table)
        self.tabs.addTab(page,"Sequence editor")

    def playback_tab(self):
        page=QWidget();v=QVBoxLayout(page);settings=QGroupBox("Playback and recording");form=QFormLayout(settings)
        self.speed_factor=QDoubleSpinBox();self.speed_factor.setRange(.1,2);self.speed_factor.setSingleStep(.1);self.speed_factor.setValue(1)
        self.cycles=QSpinBox();self.cycles.setRange(1,1000);self.cycles.setValue(1)
        self.countdown=QSpinBox();self.countdown.setRange(0,30);self.countdown.setValue(3)
        self.pre_roll=QDoubleSpinBox();self.pre_roll.setRange(0,60);self.pre_roll.setValue(1)
        self.post_roll=QDoubleSpinBox();self.post_roll.setRange(0,60);self.post_roll.setValue(1)
        self.record_policy=QComboBox();self.record_policy.addItems(("Stop sequence on recording failure","Continue sequence on recording failure"))
        for label,widget in (("Playback speed factor",self.speed_factor),("Repetitions",self.cycles),("Exit countdown before recording",self.countdown),("Pre-roll seconds",self.pre_roll),("Post-roll seconds",self.post_roll),("Recording failure policy",self.record_policy)):form.addRow(label,widget)
        v.addWidget(settings);row=QGridLayout()
        actions=(("Run sequence",lambda:self.start_run(0,self.cycles.value())),("Run & record",lambda:self.start_run(0,self.cycles.value(),True)),("Run from selected",lambda:self.start_run(max(0,self.selected_index()),1)),("Execute selected",self.execute_selected),("Step forward",self.step_forward),("Pause between waypoints",self.pause_run),("Resume",self.resume_run),("Stop",self.stop_all),("Start recording",self.manual_start_recording),("Stop recording",self.stop_recording))
        for index,(label,fn) in enumerate(actions):row.addWidget(button(label,fn),index//5,index%5)
        v.addLayout(row);self.progress=QProgressBar();v.addWidget(self.progress);self.current_label=QLabel("Idle");v.addWidget(self.current_label)
        self.elapsed_label=QLabel("Elapsed: 0 s | Completed cycles: 0");v.addWidget(self.elapsed_label)
        home=QHBoxLayout();home.addWidget(button("Capture current as home",self.capture_home));home.addWidget(button("Return to configured home",self.return_home));v.addLayout(home)
        experiment=QGroupBox("Experiment information");ef=QFormLayout(experiment);self.experiment={}
        specs=(("experiment_name","Experiment name",None),("task_category","Task category",("Grasping Variations","In-Hand Manipulation","Bimanual Manipulation","Packaging Tasks","Custom")),("package_orientation","Package orientation",None),("rotation_angle","Rotation angle",None),("rotation_direction","Rotation direction",("CW","CCW")),("active_arm","Active arm",("LeftArm","RightArm","Both")),("trial_number","Trial number",None),("notes","Notes",None),("output_directory","Output directory",None))
        for key,label,choices in specs:
            widget=QComboBox() if choices else QLineEdit()
            if choices:widget.addItems(choices)
            else:widget.setText(str(self.config.get("experiment",{}).get(key,"")))
            if key=="output_directory":
                saved=widget.text().strip()
                widget.setText(str(ROOT/(saved or "recordings")) if not Path(saved).is_absolute() else saved)
            ef.addRow(label,widget);self.experiment[key]=widget
        v.addWidget(experiment);v.addWidget(button("Mark last run result",self.mark_result));v.addStretch()
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(page)
        self.tabs.addTab(scroll,"Playback and experiment")

    def metadata(self):return {k:(w.currentText() if isinstance(w,QComboBox) else w.text()) for k,w in self.experiment.items()}
    def change_mode(self):
        if any(d.connected for d in self.devices.values()) or self.cameras:
            self.mode.blockSignals(True);self.mode.setCurrentIndex(0 if self.mock else 1);self.mode.blockSignals(False)
            QMessageBox.warning(self,"Disconnect first","Disconnect all devices and cameras before changing mode.");return
        self.mock=self.mode.currentIndex()==0;self.devices={n:Device(n,self.mock,self.config.get("sdk_paths")) for n in DEVICE_NAMES};self.runner=SequenceRunner(self.devices,self.limits,self.emit)
        self.log("SIMULATION mode" if self.mock else "LIVE HARDWARE mode selected; no connection or movement issued")
    def connect_device(self,name):
        address,port,_=self.device_widgets[name];value=(address.text().strip(),port.value()) if port else address.text().strip()
        self.async_call(lambda:self.devices[name].connect(value),f"Connect {name}")
    def disconnect_device(self,name):self.async_call(lambda:self.devices[name].disconnect(),f"Disconnect {name}")
    def connect_all(self):
        for name in DEVICE_NAMES:self.connect_device(name)
    def disconnect_all(self):
        if self.runner.running:self.stop_all()
        for name in DEVICE_NAMES:self.disconnect_device(name)
        for name in list(self.cameras):self.disconnect_camera(name)
        for name in self.camera_widgets:self.camera_widgets[name][6].setText("Disconnected")
    def enable_arm(self,name,value):self.async_call(lambda:self.devices[name].enable(value),f"{'Enable' if value else 'Disable'} {name}")
    def refresh_status(self):
        if self.run_started and (self.runner.running or self.launching):
            self.elapsed_label.setText(f"Elapsed: {time.monotonic()-self.run_started:.1f} s | Completed cycles: {getattr(self,'completed_cycles',0)}")
        for name,device in self.devices.items():
            self.device_widgets[name][2].setText(f"{'Connected' if device.connected else 'Disconnected'} | {'Enabled' if device.enabled else 'Disabled'} | Ref: {device.reference} | Fault: {device.fault}")
            if device.connected and not self.runner.running and name.endswith("arm") and not self.mock and time.monotonic()-self.last_live_poll>=0.5:
                self.async_call(device.read,f"Read {name}")
            if name.endswith("arm"):
                for i,label in enumerate(self.arm_controls[name][1]):label.setText(f"{device.positions[i]:.2f}°" if device.connected else "—")
            else:
                for i,label in enumerate(self.hand_controls[name][1]):
                    source="SIM" if device.mock else ("M" if device.measured else "C")
                    label.setText(f"{source} {device.positions[i]:.0f}" if device.connected else "—")
        for name,camera in self.cameras.items():self.camera_widgets[name][6].setText(f"{'REC' if camera.recording else 'LIVE'} | {camera.actual_fps:.1f} actual FPS | {camera.dropped} dropped")
        if time.monotonic()-self.last_live_poll>=0.5:self.last_live_poll=time.monotonic()
    def update_motion_controls(self,name,motion):
        controls=self.arm_controls.get(name)
        if not controls:return
        controls[4].setVisible(motion=="Joint")
        controls[5].setVisible(motion in ("Base","Tool"))
    def manual_move(self,name,values,speed):
        if self.runner.running or self.launching:
            self.log("Manual motion blocked during playback");return
        if name in self.pending:
            if name.endswith("hand"):self.pending_targets[name]=(values,speed)
            else:self.log("Arm command already in progress")
            return
        if not self.mock and name.endswith("_arm") and not self.arm_limits_verified(name):
            self.log("Live motion blocked: verify manufacturer joint limits in config.json first");return
        self.pending.add(name)
        stop_event=threading.Event();self.manual_stops[name]=stop_event
        def work():
            try:self.devices[name].move(values,speed,180,self.limits,stop_event)
            finally:self.emit("manual_done",name)
        self.async_call(work,f"Move {name}")
    def jog(self,name,index,delta,speed):
        values=self.devices[name].positions[:];values[index]+=delta;self.manual_move(name,values,speed)
    def cartesian_jog(self,name,motion,axis,delta,speed):
        if motion=="Joint":
            self.log("Select Base or Tool motion type for Cartesian jogging");return
        if self.runner.running or self.launching:
            self.log("Manual motion blocked during playback");return
        if name in self.pending:
            self.log("Arm command already in progress");return
        if not self.mock and not self.arm_limits_verified(name):
            self.log("Live motion blocked: verify manufacturer joint limits in config.json first");return
        self.pending.add(name)
        stop_event=threading.Event();self.manual_stops[name]=stop_event
        def work():
            try:self.devices[name].cartesian_move(motion,axis,delta,speed,180,stop_event)
            finally:self.emit("manual_done",name)
        self.async_call(work,f"Move {name} ({motion})")
    def start_hold_jog(self,name,motion,axis,direction,speed):
        if not self.mock and not self.arm_limits_verified(name):
            self.log("Live motion blocked: verify manufacturer joint limits in config.json first");return
        if self.runner.running or self.launching:
            self.log("Manual motion blocked during playback");return
        if self.mock:
            if motion=="Joint":self.jog(name,axis,direction,speed)
            return
        if name in self.hold_active:return
        self.hold_active[name]=True
        def work():
            try:
                self.devices[name].start_jog(motion,axis,direction,speed)
                if not self.hold_active.get(name):self.devices[name].stop_jog()
            except Exception as exc:self.emit("error",f"Jog {name}: {exc}")
        self.async_call(work,f"Start jog {name}")
    def stop_hold_jog(self,name):
        if self.mock:return
        if name not in self.hold_active:return
        self.hold_active.pop(name,None)
        self.async_call(self.devices[name].stop_jog,f"Stop jog {name}")
    def release_jog(self,name):
        if self.mock or name not in self.pending:return
        stop_event=self.manual_stops.get(name)
        if stop_event:stop_event.set()
        self.async_call(self.devices[name].stop_motion,f"Stop {name}")
    def copy_positions(self,name,targets):
        for widget,value in zip(targets,self.devices[name].positions):widget.setValue(value)
    def hand_move(self,name,values,_):self.manual_move(name,values,10)
    def update_pose_box(self,name,box):
        box.clear();box.addItems(self.config.get("poses",DEFAULT_POSES).get(name,DEFAULT_POSES[name]))
    def apply_pose(self,name,pose):
        values=self.config.get("poses",DEFAULT_POSES).get(name,DEFAULT_POSES[name])[pose]
        for widget,value in zip(self.hand_controls[name][0],values):widget.setValue(value)
        self.manual_move(name,values,10)
    def save_pose(self,name,box,widgets):
        pose,ok=QInputDialog.getText(self,"Save pose","Pose name",text=box.currentText())
        if ok and pose.strip():
            self.config.setdefault("poses",copy.deepcopy(DEFAULT_POSES)).setdefault(name,{})[pose.strip()]=[x.value() for x in widgets]
            self.update_pose_box(name,box);box.setCurrentText(pose.strip())
    def delete_pose(self,name,box):
        self.config.setdefault("poses",copy.deepcopy(DEFAULT_POSES))[name].pop(box.currentText(),None);self.update_pose_box(name,box)
    def rename_pose(self,name,box):
        old=box.currentText();new,ok=QInputDialog.getText(self,"Rename pose","New name",text=old)
        if ok and new.strip() and new.strip()!=old:
            poses=self.config.setdefault("poses",copy.deepcopy(DEFAULT_POSES))[name]
            if new.strip() in poses:QMessageBox.warning(self,"Name in use","Choose a unique pose name.");return
            poses[new.strip()]=poses.pop(old);self.update_pose_box(name,box);box.setCurrentText(new.strip())

    def selected_index(self):return self.table.currentRow()
    def refresh_table(self):
        self.table.setRowCount(len(self.waypoints))
        for row,wp in enumerate(self.waypoints):
            fields=(row+1,"Yes" if wp.enabled else "No",wp.name,", ".join(wp.devices) or "Wait",wp.speed,wp.before,wp.after,wp.mode)
            for col,value in enumerate(fields):self.table.setItem(row,col,QTableWidgetItem(str(value)))
    def edit_dialog(self,wp):
        dialog=QMessageBox(self);dialog.setWindowTitle("Edit waypoint");dialog.setText("Edit waypoint properties and selected devices in the form.")
        panel=QWidget();form=QFormLayout(panel)
        name=QLineEdit(wp.name);speed=QDoubleSpinBox();speed.setRange(1,100);speed.setValue(wp.speed)
        before=QDoubleSpinBox();before.setRange(0,3600);before.setValue(wp.before)
        after=QDoubleSpinBox();after.setRange(0,3600);after.setValue(wp.after)
        settle=QDoubleSpinBox();settle.setRange(0,60);settle.setValue(wp.hand_settle)
        enabled=QCheckBox();enabled.setChecked(wp.enabled);mode=QComboBox();mode.addItems(("sequential","concurrent"));mode.setCurrentText(wp.mode)
        notes=QLineEdit(wp.notes);live_review=QCheckBox("Reviewed for live use");live_review.setChecked(not wp.needs_live_review)
        for label,widget in (("Name",name),("Speed %",speed),("Wait before s",before),("Wait after s",after),("Hand settle s",settle),("Enabled",enabled),("Execution mode",mode),("Notes",notes),("Live review",live_review)):form.addRow(label,widget)
        checks={};targets={}
        for device in DEVICE_NAMES:
            check=QCheckBox(device.replace("_"," "));check.setChecked(device in wp.devices);checks[device]=check
            values=wp.devices.get(device,self.devices[device].positions)
            row=QHBoxLayout();row.addWidget(check);spins=[]
            for i in range(6):
                spin=QDoubleSpinBox();spin.setDecimals(2)
                low,high=self.limits[device][i] if device.endswith("arm") else (0,100)
                spin.setRange(low,high);spin.setValue(values[i]);spin.setMaximumWidth(76);row.addWidget(spin);spins.append(spin)
            form.addRow(row);targets[device]=spins
        dialog.layout().addWidget(panel,1,0,1,dialog.layout().columnCount())
        dialog.setStandardButtons(QMessageBox.Ok|QMessageBox.Cancel)
        if dialog.exec()!=QMessageBox.Ok:return False
        wp.name=name.text();wp.speed=speed.value();wp.before=before.value();wp.after=after.value();wp.hand_settle=settle.value();wp.enabled=enabled.isChecked();wp.mode=mode.currentText();wp.notes=notes.text();wp.needs_live_review=not live_review.isChecked()
        wp.devices={n:[s.value() for s in targets[n]] for n,c in checks.items() if c.isChecked()};wp.validate(self.limits);return True
    def record_current(self):
        wp=Waypoint(name=f"Waypoint {len(self.waypoints)+1}",devices={n:d.positions[:] for n,d in self.devices.items() if d.connected})
        if self.edit_dialog(wp):self.waypoints.append(wp);self.refresh_table()
    def insert_waypoint(self):
        wp=Waypoint(name="New waypoint")
        if self.edit_dialog(wp):self.waypoints.insert(max(0,self.selected_index()),wp);self.refresh_table()
    def edit_waypoint(self):
        i=self.selected_index()
        if i>=0 and self.edit_dialog(self.waypoints[i]):self.refresh_table()
    def update_from_hardware(self):
        i=self.selected_index()
        if i<0:return
        for n in self.waypoints[i].devices:
            if not self.devices[n].connected:self.log(f"{n} disconnected; waypoint unchanged");return
        names=list(self.waypoints[i].devices)
        def work():
            values={n:self.devices[n].read() for n in names}
            self.emit("waypoint_update",(i,values))
        self.async_call(work,"Update waypoint")
    def duplicate_waypoint(self):
        i=self.selected_index()
        if i>=0:self.waypoints.insert(i+1,copy.deepcopy(self.waypoints[i]));self.refresh_table()
    def delete_waypoint(self):
        i=self.selected_index()
        if i>=0:self.waypoints.pop(i);self.refresh_table()
    def reorder(self,delta):
        i=self.selected_index();j=i+delta
        if 0<=i<len(self.waypoints) and 0<=j<len(self.waypoints):
            self.waypoints[i],self.waypoints[j]=self.waypoints[j],self.waypoints[i];self.refresh_table();self.table.selectRow(j)
    def new_sequence(self):self.waypoints=[];self.path=None;self.refresh_table()
    def open_sequence(self):
        path,_=QFileDialog.getOpenFileName(self,"Open sequence",str(LIBRARY),"JSON (*.json)")
        if path:
            try:self.waypoints=load_sequence(path,self.limits);self.path=path;self.refresh_table()
            except Exception as exc:QMessageBox.critical(self,"Open failed",str(exc))
    def import_xml(self):
        path,_=QFileDialog.getOpenFileName(self,"Import igus program",str(LIBRARY),"igus XML (*.xml)")
        if not path:return
        arm,ok=QInputDialog.getItem(self,"Destination arm","Import joint positions for",("left_arm","right_arm"),0,False)
        if not ok:return
        try:
            imported=import_igus_xml(path,arm,self.limits)
            if self.waypoints and QMessageBox.question(self,"Import XML",f"Append {len(imported)} imported waypoints to the current sequence?")!=QMessageBox.Yes:return
            self.waypoints.extend(imported);self.refresh_table()
            self.log(f"Imported {len(imported)} waypoints from {path}; live review required")
        except Exception as exc:QMessageBox.critical(self,"XML import failed",str(exc))
    def save_sequence(self):
        if not self.path:return self.save_as()
        try:save_sequence(self.path,self.waypoints);self.log(f"Saved {self.path}")
        except Exception as exc:QMessageBox.critical(self,"Save failed",str(exc))
    def save_as(self):
        path,_=QFileDialog.getSaveFileName(self,"Save sequence",str(LIBRARY/"sequence.json"),"JSON (*.json)")
        if path:self.path=path;self.save_sequence()

    def connect_camera(self,name):
        if name in self.cameras:return
        preview,index,resolution,fps,mirror,rotation,status,zoom,exposure,brightness,_=self.camera_widgets[name]
        if index.value()==-1 and not self.mock:
            QMessageBox.warning(self,"Camera selection","Select a physical camera index in live mode.");return
        width,height=map(int,resolution.currentText().split("x"))
        controls={"zoom":zoom.value(),"exposure":exposure.value(),"brightness":brightness.value()}
        camera=CameraWorker(name,index.value(),width,height,fps.value(),mirror.isChecked(),int(rotation.currentText()),self.bridge.frame.emit,self.emit,controls)
        self.cameras[name]=camera;camera.start();status.setText("Connecting")
    def disconnect_camera(self,name):
        camera=self.cameras.pop(name,None)
        if camera:self.async_call(camera.close,f"Disconnect {name}")
        self.camera_widgets[name][0].clear();self.camera_widgets[name][0].setText("Disconnected")
        self.camera_widgets[name][6].setText("Disconnected")
    def on_frame(self,name,frame):
        import cv2
        if name not in self.camera_widgets:return
        rgb=cv2.cvtColor(frame,cv2.COLOR_BGR2RGB);h,w,_=rgb.shape
        image=QImage(rgb.data,w,h,3*w,QImage.Format_RGB888).copy()
        label=self.camera_widgets[name][0];label.setPixmap(QPixmap.fromImage(image).scaled(label.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation))

    def start_recording(self,metadata=None,announce=True):
        if self.run_folder:raise RuntimeError("Recording already active")
        metadata=self.metadata() if metadata is None else metadata;folder=new_run_folder(metadata["output_directory"],metadata);stem=recording_stem(metadata);clock=time.monotonic()
        started=[]
        try:
            if not self.cameras:raise RuntimeError("Connect a camera first")
            camera_labels={name:self.camera_widgets[name][10].currentText() for name in self.cameras}
            if len(camera_labels)>1 and set(camera_labels.values())!={"topcam","frontcam"}:raise RuntimeError("Assign one camera as topcam and the other as frontcam before recording")
            self.recording_files={}
            for name,camera in self.cameras.items():
                label=camera_labels.get(name,name.lower());video=folder/f"{stem}_{label}.mp4";timestamps=folder/f"{stem}_{label}_timestamps.csv";self.recording_files[name]=(video,timestamps);camera.begin_recording(video,clock);started.append(name)
            self.run_folder=folder
            save_sequence(folder/"sequence.json",self.waypoints)
            (folder/"experiment.json").write_text(json.dumps({**metadata,"result":"unreviewed","start_monotonic":clock},indent=2),encoding="utf-8")
            (self.log if announce else lambda message:self.emit("log",message))(f"Recording to {folder}")
        except Exception:
            for name in started:self.cameras[name].end_recording(self.recording_files[name][1])
            raise
    def manual_start_recording(self):
        try:self.start_recording()
        except Exception as exc:QMessageBox.critical(self,"Recording failed",str(exc))
    def stop_recording(self):
        if not self.run_folder:return
        folder=self.run_folder
        for name,camera in self.cameras.items():
            paths=self.recording_files.get(name)
            if paths:camera.end_recording(paths[1])
        self.log("Recording stopped");self.run_folder=None;self.recording_files={}
    def start_run(self,start,cycles,record=False):
        if not self.waypoints:QMessageBox.warning(self,"Empty sequence","Add a waypoint first.");return
        if self.runner.running or self.launching or self.pending:return
        if record and set(self.cameras)!={"Overhead","Side"}:
            QMessageBox.critical(self,"Cameras required","Connect both Overhead and Side cameras before an automatically recorded run.");return
        arm_motion_names={
            device_name
            for waypoint in self.waypoints[start:]
            for device_name in waypoint.devices
            if device_name.endswith("_arm")
        }
        missing_limits=[name for name in sorted(arm_motion_names) if not self.arm_limits_verified(name)]
        if not self.mock and missing_limits:
            QMessageBox.critical(self,"Limits required","Verify manufacturer joint limits for " + ", ".join(missing_limits) + " in config.json before running arm motion.");return
        if not self.mock and any(w.needs_live_review for w in self.waypoints[start:]):
            QMessageBox.critical(self,"Review required","Imported XML waypoints must be reviewed and marked for live use in the waypoint editor.");return
        action="execute and record the sequence" if record else "execute the sequence"
        if QMessageBox.question(self,"Confirm motion",f"{action.capitalize()}? Verify both arms' paths and clearances. Collision avoidance is not guaranteed.")!=QMessageBox.Yes:return
        waypoints=copy.deepcopy(self.waypoints)
        # Capture UI fields on the Qt thread; the combined workflow starts recording after the exit countdown.
        record_metadata=self.metadata() if record else None
        countdown=self.countdown.value();pre=self.pre_roll.value() if record else 0;factor=self.speed_factor.value()
        self.launch_cancel.clear();self.launching=True;self.run_started=time.monotonic();self.completed_cycles=0
        def launch():
            try:
                for remaining in range(countdown,0,-1):
                    self.emit("log",f"Starting in {remaining}")
                    if self.launch_cancel.wait(1):return
                if record:
                    try:self.start_recording(metadata=record_metadata,announce=False)
                    except Exception as exc:
                        self.emit("error",f"Recording failed: {exc}")
                        if self.record_policy.currentIndex()==0:return
                    if self.run_folder and self.launch_cancel.wait(pre):return
                self.runner.run(waypoints,start,cycles,factor,callback=lambda:self.emit("run_finished",None))
            finally:
                self.launching=False
                if self.launch_cancel.is_set():self.emit("run_finished",None)
        self.async_call(launch,"Run sequence")
        self.log(f"Run queued: {countdown:g}s exit countdown" + (f", then {pre:g}s recording pre-roll" if record else ""))
    def execute_selected(self):
        i=self.selected_index()
        if i>=0:
            original=self.waypoints;self.waypoints=[original[i]]
            try:self.start_run(0,1)
            finally:self.waypoints=original
    def step_forward(self):
        i=min(len(self.waypoints)-1,max(0,self.selected_index()+1));self.table.selectRow(i);self.execute_selected()
    def pause_run(self):self.runner.pause.set();self.log("Pause requested between waypoints; active motion continues")
    def resume_run(self):self.runner.pause.clear();self.log("Resumed")
    def stop_all(self):
        self.launch_cancel.set();self.pending_targets.clear()
        for name in list(self.hold_active):self.stop_hold_jog(name)
        for stop_event in self.manual_stops.values():stop_event.set()
        self.runner.halt();self.log("Stop requested. Physical E-stop is required for immediate safety.")
    def capture_home(self):
        home={n:d.positions[:] for n,d in self.devices.items() if n.endswith("arm") and d.connected}
        if home:self.config["home"]=home;self.log("Current measured arm positions saved as home")
    def return_home(self):
        home=self.config.get("home",{})
        if not home:QMessageBox.warning(self,"No home","Capture a home position first.");return
        if QMessageBox.question(self,"Confirm home motion","Move connected arms to the configured home positions? Verify both paths and clearances.")!=QMessageBox.Yes:return
        wp=Waypoint("Configured home",home,speed=10,mode="sequential")
        original=self.waypoints;self.waypoints=[wp]
        try:self.start_run(0,1)
        finally:self.waypoints=original
    def mark_result(self):
        root=Path(self.metadata()["output_directory"])
        folders=sorted((p for p in root.glob("*/experiment.json")),key=lambda p:p.stat().st_mtime,reverse=True)
        if not folders:return
        result,ok=QInputDialog.getItem(self,"Mark result","Result",("unreviewed","successful","unsuccessful"),0,False)
        if ok:
            path=folders[0];data=json.loads(path.read_text(encoding="utf-8"));data["result"]=result;path.write_text(json.dumps(data,indent=2),encoding="utf-8")
    def on_event(self,kind,value):
        if kind=="camera_off":self.camera_widgets[value][6].setText("Disconnected")
        elif kind=="manual_done":
            self.pending.discard(value)
            self.manual_stops.pop(value,None)
            target=self.pending_targets.pop(value,None)
            if target and not self.runner.running and not self.launching:self.manual_move(value,*target)
        elif kind=="waypoint":self.current_label.setText(f"Waypoint {value[0]+1}, cycle {value[1]}");self.log(self.current_label.text())
        elif kind=="progress":
            self.progress.setMaximum(max(1,value[1]));self.progress.setValue(value[0]);self.completed_cycles=max(self.completed_cycles,value[2]-1)
            if value[0]==value[1]:self.completed_cycles=value[2]
        elif kind=="waypoint_update":
            index,values=value
            if index<len(self.waypoints):self.waypoints[index].devices.update(values);self.refresh_table()
        elif kind=="run_finished":
            if self.run_folder:
                delay=self.post_roll.value();QTimer.singleShot(int(delay*1000),self.stop_recording)
        else:
            self.log(f"{kind.upper()}: {value}")
            if kind=="error":
                message=str(value)
                for name,widgets in self.device_widgets.items():
                    if message.startswith(f"Connect {name}:"):
                        widgets[2].setText("Connection error")
                        break
            if kind=="error" and self.run_folder and any(str(value).startswith(f"{name}:") for name in self.camera_widgets):
                if self.record_policy.currentIndex()==0:self.stop_all()
    def closeEvent(self,event):
        self.stop_all()
        if self.runner.running or self.launching or self.pending:
            self.log("Waiting for active commands to finish before closing")
            event.ignore();return
        self.stop_recording()
        for camera in self.cameras.values():camera.close()
        for device in self.devices.values():
            try:device.disconnect()
            except Exception:pass
        self.config["addresses"]={n:self.device_widgets[n][0].text() for n in DEVICE_NAMES}
        self.config["ports"]={n:self.device_widgets[n][1].value() for n in ("left_arm","right_arm")}
        self.config["cameras"]={n:{"index":w[1].value(),"resolution":w[2].currentText(),"fps":w[3].value(),"mirror":w[4].isChecked(),"rotation":int(w[5].currentText()),"zoom":w[7].value(),"exposure":w[8].value(),"brightness":w[9].value(),"recording_role":w[10].currentText()} for n,w in self.camera_widgets.items()}
        experiment=self.metadata()
        output=Path(experiment["output_directory"])
        try:experiment["output_directory"]=str(output.relative_to(ROOT))
        except ValueError:pass
        self.config["experiment"]=experiment;CONFIG.write_text(json.dumps(self.config,indent=2),encoding="utf-8")
        event.accept()

if __name__=="__main__":
    app=QApplication(sys.argv);window=Window();window.show();sys.exit(app.exec())
