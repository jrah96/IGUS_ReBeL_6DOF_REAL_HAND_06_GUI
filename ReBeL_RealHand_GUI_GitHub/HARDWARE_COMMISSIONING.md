# Hardware commissioning checklist

This checklist is for the return to the lab. All hardware items are **pending**. Today's mock tests do not validate a physical arm, hand, CAN adapter, or webcam.

## Before connecting

- [ ] Confirm the physical emergency stops work and are reachable from the operating position.
- [ ] Clear each arm's workspace. Remove the medication package and other loose objects for first motion tests.
- [ ] Confirm the two arm IP addresses and subnet routes with the USB Ethernet adapters. Label left and right cables.
- [ ] Confirm each PCAN adapter's bus number and which O6 hand is attached. The historical scripts disagree on this mapping.
- [ ] Identify overhead and side webcam indices using the live preview. Verify that the laptop's built-in camera is not selected by mistake.
- [ ] Read the exact joint limits from each installed ReBeL model and enter them separately in `config.json`. Only then set `limits_verified` to `true`.
- [ ] Back up the edited `config.json` and the sequence library.

## Device-by-device checks

- [ ] Connect only the left arm. Confirm its reported current joints, reference state, fault state, and enabled state before enabling it.
- [ ] Repeat for the right arm. Check that left and right labels match physical motion.
- [ ] With each arm alone and a clear workspace, test a small joint jog at conservative speed. Compare displayed feedback with the physical pose.
- [ ] During a small test move, check the software Stop button. Record its latency. Confirm the physical E-stop remains the immediate safety control.
- [ ] Connect only the left O6. Verify adapter identity and the SDK actuator order: thumb flex, thumb abduction, index, middle, ring, pinky.
- [ ] Repeat for the right O6. Check measured versus commanded values and settle time. Adjust each hand's pose presets independently.
- [ ] Connect each webcam separately. Verify orientation, requested and actual resolution/FPS, exposure controls, and preview responsiveness.

## First integrated run

- [ ] Review imported XML waypoints in the editor. The import preserves absolute joint targets and timed waits; acceleration and smoothing are not reproduced. Mark live review complete only after checking each path.
- [ ] Review every waypoint's selected devices, joint limits, speed, waits, and hand targets. Confirm devices omitted from a waypoint remain still.
- [ ] Dry-run the sequence in simulation and inspect the saved JSON.
- [ ] On hardware, execute one waypoint at a time at low speed with one operator at the E-stop. Check both arms' clearance throughout the path; the app does not perform collision avoidance.
- [ ] Test a hand-only waypoint, an arm-only waypoint, a wait-only waypoint, and a concurrent waypoint separately.
- [ ] Run both cameras manually and check MP4 playback duration, frame timing CSVs, and disk space.
- [ ] Run one short automatically recorded trial. Verify pre-roll, post-roll, sequence JSON, metadata, event log, unique folder name, and both videos.
- [ ] Test an intentional communication interruption and confirm playback stops without automatic resume.
- [ ] Record the observed results and any changes to limits, adapter mapping, camera indices, and settle times before routine experiments.
