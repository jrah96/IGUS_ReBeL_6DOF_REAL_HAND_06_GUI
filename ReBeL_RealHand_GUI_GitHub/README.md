# Dual Arm Studio

PySide6 desktop application for teaching and recording dual-arm manipulation. It starts in **SIMULATION** with no device connected and issues no hardware commands at startup. You can use the complete mock workflow on this laptop without external equipment.

## Launch today

On Windows, install Python 3.11 or 3.12, copy `config.example.json` to `config.json`, edit the local hardware settings, and run `setup.bat`. Setup creates `.venv` inside this project and installs the pinned dependencies. Then run `launch.bat`. The portable copy uses only project-relative paths and does not depend on the original GUI folder.

The machine-local `.venv`, `config.json`, recordings, logs, caches, and credentials are intentionally excluded from version control.

## Try the workflow without hardware

1. Leave **SIMULATION** selected. Click **Connect all**, then **Enable** for the left and right mock arms. Connection alone never moves an arm.
2. Use the arm `+` and `−` buttons or **Move to entered**. Set **Motion type** to **Joint** for joint jogging, **Base** for Cartesian X/Y/Z and A/B/C moves in the base frame, or **Tool** for moves relative to the tool/TCP frame. The GUI shows only the controls for the selected motion type. Hold a jog button to use the controller's continuous jog stream and release it to stop live arm motion. The displayed angles update throughout simulated joint movement. Move hand sliders or apply the separate left and right pose presets.
3. Open **Sequence editor** and choose **Record current position**. Select any combination of arms and hands. Edit values, waits, speed, mode, name, notes, and enabled status. Add an empty-device waypoint for a timed wait. Duplicate, delete, update, and reorder rows as needed.
4. Click **Open** to load `sequences/simulation_demo.json` for a ready-made mock-only example. Click **Save** or **Save As** to write versioned JSON. **Import igus XML** accepts absolute `Joint` moves and timed `Wait` commands from a `<Program>` file. It rejects unsupported commands rather than silently changing their meaning. Choose which arm receives imported joint positions.
5. In **Cameras**, the copied lab setup defaults to the two external cameras at indices `1` and `2`; click **Connect** on both to preview them. Select **Simulated camera** (`-1`) when you are testing without cameras. In simulation mode, physical camera indices are also allowed.
6. In **Cameras**, choose each device's **Recording filename** role (`frontcam` or `topcam`). This role is independent of the USB device index, so cameras can be plugged in in either order. Assign each role once before a two-camera recording. In **Playback and experiment**, enter an output directory and experiment details. Use **Run sequence** for a sequence-only test. Use **Run & record** for the combined workflow: the exit countdown runs first, recording starts only after the countdown, optional pre-roll follows, and then the sequence starts. Post-roll continues recording after the sequence. Camera files use the experiment fields and date, such as `GraspingVariations_TOPEDGE_0_CCW_RightArm_20261203_frontcam.mp4` and the matching `_topcam.mp4`; the camera timestamp CSV has the same stem. The confirmation explains that collision avoidance is not provided. Review both videos, frame timestamp CSV files, sequence JSON, metadata, and execution log in the unique run folder.

The playback controls also support starting from a selected waypoint, executing a single waypoint, stepping forward, pausing **between** waypoints, resuming, and stopping. Manual recording can run without a sequence. The software Stop cancels mock motion and future waypoints. It is not an emergency stop for a physical robot.

## Installed and tested

The GUI launched in the installed Python environment on this Windows laptop. Automated Qt tests exercised connecting and enabling mock devices, arm jogging with changing feedback, hand commands, waypoint recording and editing, inserting, duplicating, deleting, reordering, JSON save/load, XML import, mode switching, simulated camera preview, manual video recording, and automatic dual-camera recording through a simulated sequence. Run the suite with:

```powershell
"%LOCALAPPDATA%\DualArmStudio\venv\Scripts\python.exe" -m unittest discover -s tests -v
```

The direct SDK imports were checked against the existing research source trees. No physical arm, hand, PCAN adapter, or external webcam has been connected or tested here. See [HARDWARE_COMMISSIONING.md](HARDWARE_COMMISSIONING.md) before live use.

## Live hardware remains pending

The mode selector switches between mock and physical device adapters without source edits. Live arm movement is blocked until the exact manufacturer joint limits are entered in `config.json` and `limits_verified` is set to `true` after checking the physical equipment. XML-imported joint moves are separately flagged for live review; the app does not reproduce XML acceleration or smoothing. Verify the arm IPs, PCAN bus mapping, feedback, stop response, camera modes, and dual-arm clearances in the lab. The historical hand scripts disagree on PCAN bus mapping, so do not rely on the defaults without tracing the adapters.

The live-hardware SDKs are expected under `sdk/cri_lib` and `sdk/realhand/src`, or may be configured with approved absolute paths in `config.json`. The source copy supplied for this portable project did not contain materialized SDK files to redistribute; see `sdk/README.md`. Install the approved igus/CRI SDK, RealHand O6 SDK, and PCAN adapter driver separately. The current copied lab configuration uses the right O6 on `PCAN_USBBUS1` and external cameras on indices `1` and `2`; verify those values if adapters or USB order change. Camera zoom, exposure, and brightness are attempted on connection and the driver response is logged. CAN adapter auto-detection, standalone Python export, and active-motion pause are not implemented.

The XML subset follows the [official iRC program example](https://wiki.cpr-robots.com/index.php/Transferring_Robot_Programs_via_CRI). A future lab export may contain additional commands; the importer will report those explicitly for review.
