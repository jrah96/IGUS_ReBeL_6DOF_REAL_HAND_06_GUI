"""Threaded playback and recording with a common monotonic clock."""
import csv
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_EXCEPTION
from datetime import datetime
from pathlib import Path

class SequenceRunner:
    def __init__(self, devices, limits, event):
        self.devices, self.limits, self.event = devices, limits, event
        self.stop = threading.Event(); self.pause = threading.Event()
        self.running = False; self.thread = None
    def halt(self):
        self.stop.set(); self.pause.clear()
        for device in self.devices.values():
            if device.name.endswith("arm"):
                threading.Thread(target=self._stop_device,args=(device,),daemon=True).start()
    def _stop_device(self,device):
        try: device.stop_motion()
        except Exception as exc: self.event("error",f"Stop command: {exc}")
    def _wait(self,seconds):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if self.stop.wait(min(.05,end-time.monotonic())): raise RuntimeError("Stopped")
    def run(self,waypoints,start=0,cycles=1,speed_factor=1,callback=None):
        if self.running: raise RuntimeError("Already running")
        for wp in waypoints: wp.validate(self.limits)
        self.stop.clear();self.pause.clear();self.running=True
        def work():
            try:
                total=sum(w.enabled for w in waypoints[start:])+sum(w.enabled for w in waypoints)*(cycles-1);done=0
                for cycle in range(cycles):
                    for index in range(start if cycle==0 else 0,len(waypoints)):
                        wp=waypoints[index]
                        if not wp.enabled: continue
                        while self.pause.is_set():
                            if self.stop.wait(.05): raise RuntimeError("Stopped")
                        if self.stop.is_set(): raise RuntimeError("Stopped")
                        self.event("waypoint",(index,cycle+1))
                        self._wait(wp.before)
                        def issue(name,target):
                            self.devices[name].move(target,min(100,wp.speed*speed_factor),180,self.limits,self.stop)
                            if name.endswith("hand"):
                                self.event("log",f"{name}: completion estimated after {wp.hand_settle:g}s")
                                self._wait(wp.hand_settle)
                        if wp.mode=="concurrent" and len(wp.devices)>1:
                            with ThreadPoolExecutor(max_workers=len(wp.devices)) as pool:
                                futures=[pool.submit(issue,n,v) for n,v in wp.devices.items()]
                                done_now,_=wait(futures,return_when=FIRST_EXCEPTION)
                                if any(f.exception() for f in done_now):self.stop.set()
                                for future in futures: future.result()
                        else:
                            for name,target in wp.devices.items(): issue(name,target)
                        self._wait(wp.after);done+=1
                        self.event("progress",(done,total,cycle+1))
                self.event("done","Sequence complete")
            except Exception as exc:
                self.stop.set();self.event("error",str(exc))
            finally:
                self.running=False
                if callback: callback()
        self.thread=threading.Thread(target=work,daemon=True);self.thread.start()

class CameraWorker:
    def __init__(self,name,index,width,height,fps,mirror,rotation,frame_cb,event,controls=None):
        self.name,self.index,self.width,self.height,self.fps=name,index,width,height,fps
        self.mirror,self.rotation,self.frame_cb,self.event=mirror,rotation,frame_cb,event
        self.controls=controls or {}
        self.stop=threading.Event();self.lock=threading.Lock();self.thread=None;self.cap=None
        self.writer=None;self.recording=False;self.timestamps=[];self.actual_fps=0;self.dropped=0;self.frames=0
    def start(self):
        import cv2
        if self.thread and self.thread.is_alive(): return
        self.stop.clear()
        def loop():
            if self.index == -1:
                import numpy as np
                class SimCapture:
                    def __init__(self,width,height,fps):self.width,self.height,self.fps=width,height,fps;self.count=0
                    def isOpened(self):return True
                    def set(self,prop,value):return True
                    def get(self,prop):return {3:self.width,4:self.height,5:self.fps}.get(prop,0)
                    def read(self):
                        time.sleep(1/self.fps);self.count+=1
                        frame=np.zeros((self.height,self.width,3),dtype=np.uint8)
                        frame[:]=(30,45,65)
                        cv2.putText(frame,f"SIMULATED {self.count}",(30,80),cv2.FONT_HERSHEY_SIMPLEX,1,(230,230,230),2)
                        return True,frame
                    def release(self):pass
                cap=SimCapture(self.width,self.height,self.fps)
            else:cap=cv2.VideoCapture(self.index,cv2.CAP_DSHOW)
            if not cap.isOpened(): self.event("error",f"{self.name}: camera {self.index} unavailable");return
            self.cap=cap
            for prop,value in ((cv2.CAP_PROP_FOURCC,cv2.VideoWriter_fourcc(*"MJPG")),(cv2.CAP_PROP_FRAME_WIDTH,self.width),(cv2.CAP_PROP_FRAME_HEIGHT,self.height),(cv2.CAP_PROP_FPS,self.fps)): cap.set(prop,value)
            if self.index != -1:
                for label,prop in (("zoom",cv2.CAP_PROP_ZOOM),("exposure",cv2.CAP_PROP_EXPOSURE),("brightness",cv2.CAP_PROP_BRIGHTNESS)):
                    if label in self.controls:
                        if cap.set(prop,self.controls[label]):self.event("log",f"{self.name}: {label} readback {cap.get(prop):.2f}")
                        else:self.event("log",f"{self.name}: {label} control unsupported by driver")
            self.event("log",f"{self.name}: driver mode {int(cap.get(3))}x{int(cap.get(4))} @ {cap.get(5):.1f} FPS")
            last=None;failures=0
            try:
                while not self.stop.is_set():
                    ok,frame=cap.read();now=time.monotonic()
                    if not ok:
                        self.dropped+=1;failures+=1
                        if failures>30: raise RuntimeError("Repeated frame read failure")
                        continue
                    failures=0;self.frames+=1
                    if last: self.actual_fps=.9*self.actual_fps+.1/(now-last) if self.actual_fps else 1/(now-last)
                    last=now
                    if self.mirror: frame=cv2.flip(frame,1)
                    if self.rotation: frame=cv2.rotate(frame,{90:cv2.ROTATE_90_CLOCKWISE,180:cv2.ROTATE_180,270:cv2.ROTATE_90_COUNTERCLOCKWISE}[self.rotation])
                    with self.lock:
                        if self.recording:
                            if self.writer is None: raise RuntimeError("Recorder unavailable")
                            slot=int((now-self.start_time)*self.record_fps)
                            while self.last_slot<slot: self.writer.write(frame);self.last_slot+=1
                            self.timestamps.append((self.frames,now,slot))
                    self.frame_cb(self.name,frame)
            except Exception as exc: self.event("error",f"{self.name}: {exc}")
            finally:
                with self.lock: self._close_writer()
                cap.release();self.cap=None;self.event("camera_off",self.name)
        self.thread=threading.Thread(target=loop,daemon=True);self.thread.start()
    def begin_recording(self,path,clock_start):
        import cv2
        with self.lock:
            if self.cap is None: raise RuntimeError(f"{self.name} disconnected")
            width,height=int(self.cap.get(3)),int(self.cap.get(4))
            if self.rotation in (90,270):width,height=height,width
            fps=self.actual_fps if 1<=self.actual_fps<=120 else float(self.cap.get(5))
            if not 1<=fps<=120:fps=self.fps
            writer=cv2.VideoWriter(str(path),cv2.VideoWriter_fourcc(*"mp4v"),fps,(width,height))
            if not writer.isOpened(): raise RuntimeError(f"Cannot create {path}")
            self.writer=writer;self.record_fps=fps;self.start_time=clock_start;self.last_slot=-1;self.timestamps=[];self.recording=True
    def _close_writer(self):
        if self.writer:self.writer.release()
        self.writer=None;self.recording=False
    def end_recording(self,path):
        with self.lock:
            self._close_writer()
            with Path(path).open("w",newline="",encoding="utf-8") as fh:
                writer=csv.writer(fh);writer.writerow(("capture_frame","monotonic_seconds","video_frame_slot"));writer.writerows(self.timestamps)
    def close(self):
        self.stop.set()
        # DirectShow reads can block independently of the worker event. Release
        # the capture handle here as well so Disconnect all actually frees the
        # camera for the next connection.
        with self.lock:
            cap=self.cap
        if cap is not None:
            try:cap.release()
            except Exception:pass
        if self.thread:self.thread.join(timeout=3)

def new_run_folder(root,metadata):
    slug=lambda value:re.sub(r"[^A-Za-z0-9]+","",str(value)) or "NA"
    prefix="_".join(slug(metadata.get(k,"")) for k in ("task_category","package_orientation","rotation_angle","rotation_direction","active_arm"))
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    for n in range(1000):
        folder=root/f"{prefix}_{datetime.now():%Y%m%d_%H%M%S}_{n:03d}"
        try:folder.mkdir();return folder
        except FileExistsError:continue
    raise RuntimeError("Unable to allocate run folder")

def recording_stem(metadata):
    slug=lambda value:re.sub(r"[^A-Za-z0-9]+","",str(value)) or "NA"
    prefix="_".join(slug(metadata.get(k,"")) for k in ("task_category","package_orientation","rotation_angle","rotation_direction","active_arm"))
    return f"{prefix}_{datetime.now():%Y%m%d}"
