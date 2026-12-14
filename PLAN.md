# Project Plan: Mouse / RC-Car Control from a Smartwatch — Wrist Camera + IMU

_Last updated: 2026-12-14 (hardware decisions added; Stage 1 split into 1a full pipeline / 1b fixed crop)_

## Goal

A wide-angle camera on the watch strap (finger pose) and the watch gyro/accelerometer (wrist orientation) control a mouse cursor or an RC car. The mapping from sensors to output is **learned from user behavior**, not set by a manual calibration routine.

- **Research contribution:** a co-adaptive calibration protocol (Stage 4). This is the novel part of the project.
- **Engineering contribution:** a hand-pose model built for the wrist-camera viewpoint, fused with the IMU in real time.
- **Overall success metric:** Fitts' law throughput close to a touchpad, and negligible drift after 10 minutes of use.

## Hardware decisions

- **One camera to start, on the palm side of the strap.** A pod raised about 1.2–1.5 cm off the skin, tilted about 15° toward the palm, with a ~160° fisheye lens. A second camera on the back of the wrist is deferred.
- **Why the palm side:** a 2-D ray-trace model showed the palm camera sees the fingers directly in the common poses (neutral or slightly flexed wrist, pinch, light grip). A back-of-wrist camera loses the fingers as soon as they curl. _(Rough sagittal model, one finger, no thumb or lateral view — to be checked physically in Stage 1.)_
- **Known blind zone:** wrist bent back (extension ≳ 30°) with curled fingers — the heel of the palm hides the fingers. Two cameras would still leave this gap.
- **Blind zone used as a "clutch" command:** wrist extension with the fingers out of view freezes the cursor / stops the car; releasing it resumes control (like lifting a mouse). Detected from the image (heel fills the frame, no finger keypoints), confirmed by the forearm IMU.
- **Command vocabulary limited to well-seen poses:** neutral or slightly flexed wrist with pinch, tap, point, light fist and single-finger flexion.

## Roadmap

| Stage | Weeks | Focus | Checkpoint |
| --- | --- | --- | --- |
| 1a. Baseline, full pipeline | 1 | Unmodified MediaPipe (palm detection + landmarks) from the wrist viewpoint | CP1a |
| 1b. Baseline, fixed crop | 1 | Landmark model only, on a fixed crop (no palm detection) | CP1 (pass → skip to Stage 3) |
| 2. Dedicated model | 2–5 | Dataset + student model training | CP2.1, CP2.2 |
| 3. Sensor fusion | 6–7 | ESKF: gyro + finger pose | CP3 |
| 4. Calibration protocol | 8–12 | Co-adaptive calibration (**research core**) | CP4 |

About 12 weeks full-time. If CP1 passes, Stage 2 is skipped and the plan shortens by about 4 weeks.

---

## Stage 1 — Evaluate the existing MediaPipe model (week 1)

**Question:** is MediaPipe good enough from the wrist viewpoint, or is a dedicated model required?

Two sub-stages: first the unmodified pipeline as a reference, then the fixed-crop variant, evaluated on **the same recordings** so the two are directly comparable.

**Metrics (both sub-stages):** latency, FPS, detection rate, joint-angle jitter at rest (°), joint-angle error vs. external camera (°), clutch detection accuracy and delay.

### Stage 1a — Full MediaPipe pipeline

Run the unmodified Hand Landmarker (palm detector + landmark model, `VIDEO` mode with tracking) — `stage1_baseline/hand_stream.py`.

1. **First run:** webcam, then the ELP fisheye camera when it arrives; save raw video of every session alongside the landmark stream, so 1b can be run on the same frames.
2. **Fisheye calibration:** calibrate the wide-angle camera's intrinsics with a checkerboard (`cv2.fisheye`); undistort before inference. Compare raw vs. undistorted input.
3. **Runtime:** measure latency and FPS on the laptop and on the target hardware (Raspberry Pi / phone).
4. **Accuracy, standard viewpoint:** external side camera — baseline for jitter and detection rate.
5. **Accuracy, wrist viewpoint:** same movements recorded simultaneously from both cameras; compare joint angles against the external camera. Test only the command poses (see Hardware decisions). Log how often the palm detector fails to (re)acquire the hand.
6. **Mount geometry:** a quick physical test of standoff (1.0 / 1.5 / 2.0 cm) and tilt before fixing the pod design.
7. **Clutch detection:** record wrist-extension episodes and measure how reliably "fingers out of view" is detected (hit rate, false triggers, detection delay).

**Checkpoint 1a:** reference numbers for all metrics from the wrist view; a diagnosis of where failures come from (palm detection vs. landmark model).

### Stage 1b — Fixed crop, no palm detection

The camera is rigidly mounted, so the hand is always in the same region: the palm detector is unnecessary and may be the main failure point from this viewpoint.

1. **Setup:** extract `hand_landmarks_detector.tflite` from `hand_landmarker.task` and run it directly on a fixed crop (chosen once per mount, from the 1a recordings).
2. **Re-run on the 1a recordings:** same metrics, side by side with 1a.
3. **Runtime:** latency and FPS without palm detection, on laptop and target hardware.
4. **Clutch detection:** with no palm detector, "fingers out of view" must come from the landmark model's presence score — re-measure hit rate and false triggers.

**Checkpoint 1 — decision** (best of 1a / 1b):

- Mean error < ~10° and detection rate > 90% → skip Stage 2, go to Stage 3.
- Otherwise → Stage 2. The synchronized recordings already start the dataset.

---

## Stage 2 — Dedicated model for the wrist camera (weeks 2–5)

A student model learns to predict joint angles from the wrist-camera image; a teacher (MediaPipe on an external camera) provides the labels. **No 6-DoF extrinsic calibration between the cameras is needed:** joint angles are independent of the camera frame.

### 2.1 Dataset

1. **Synchronization:** shared timestamps + a sync event (clap / LED flash), fine alignment by cross-correlating motion signals.
2. **Labels:** 15–20 angles (MCP/PIP/DIP flexion + MCP abduction) computed from the teacher's `world_landmarks`, smoothed with a One Euro / Savitzky-Golay filter.
3. **Quality filtering:** drop frames where the teacher is unsure (low presence score, angle jumps).
4. **Recording protocol:** 30–60 minutes over several sessions; remove and re-mount the watch between sessions; varied lighting and backgrounds; gestures + free movement.
5. **Reference frame:** a neutral-hand frame at the start of each session (the DeltaDorsal trick).

**Checkpoint 2.1:** 50–100k labeled frames, split by session (not randomly), with a visual check of a sample.

### 2.2 Iterative training

- **Architecture:** frozen pretrained backbone (DINOv2/v3-S, or MobileNetV4 for edge) + neutral reference-frame input + temporal head (GRU / 1D-conv over 5–10 frames) → 15–20 angles.
- **Loss:** `1 - cos(Δθ)` per angle (handles wrap-around).
- **Experiment order:** 5 flexion angles only → all angles → fine-tune last blocks → add reference frame.
- **Each iteration:** evaluate on an unseen session, analyze errors per finger and per pose, record targeted data for weak poses.

**Checkpoint 2.2 — "good enough":** mean angle error ≤ 10° on a new session (DorsalNet reported 8.81° with a user-specific model); inference ≤ 33 ms per frame. Expected ceiling: teacher accuracy. To go beyond it: stereo teacher or WiLoR.

---

## Stage 3 — Sensor fusion (weeks 6–7)

The two sensors are complementary, not redundant: the wrist camera sees the fingers relative to the wrist; the gyro and accelerometer give wrist orientation in the world. Output: one synchronized stream.

1. **State:** wrist orientation (quaternion), gyro bias, 21 keypoints / joint angles.
2. **ESKF:** gyro propagates orientation at 100–200 Hz; accelerometer corrects pitch/roll from gravity.
3. **Fingers:** arrive at 30–60 fps; interpolate / Kalman-filter up to IMU rate, compensating camera latency.
4. **Bonus (VIO):** the wide-angle lens also sees the background — optical flow of the scene corrects yaw and gyro drift. This doubles as the planned C++ ESKF/VIO project, on real data.
5. **Stream format:** `t, q_wrist, ω_corrected, b_gyro, angles[15–20], keypoints[21×3], confidence`.

**Checkpoint 3:** unified stream at IMU rate, end-to-end latency < 50 ms, yaw drift at rest < 2°/min, gestures (pinch / tap) detected from the joint angles.

---

## Stage 4 — Co-adaptive calibration protocol (weeks 8–12)

The system starts by tracking a known pattern, hands control over to the user gradually, and keeps learning from the user's corrections. This is the direct analogue of **Closed-Loop Decoder Adaptation (CLDA)** in brain-computer interfaces (ReFIT-KF by Gilja et al.; work by Carmena and Orsborn) — the place to look for prior work. _(References from memory — verify before citing.)_

### The calibrated model

A small parametric mapping from the Stage 3 stream to the output: gyro bias, watch→screen rotation matrix, nonlinear gain curve, dead-zone, smoothing constant. Few parameters → fast, stable convergence; add a residual network only if needed.

### Three phases

1. **A — Initial calibration by pursuit:** the cursor or car moves slowly along a known pattern (circle, figure-eight, straight lines) and the user tries to follow it. Intent is known, so this is clean system identification (regression / EKF). Patterns that excite different axes and speeds keep every parameter identifiable.
2. **B — Gradual handover (shared control):** output = α·pattern + (1−α)·user; α decays from 1 to 0 as tracking error shrinks. Parameters keep updating in parallel.
3. **C — Free use, learning from corrections:** intent is no longer known and is estimated: the click point is the target, the last movement before it is the error vector. As in ReFIT: assume the user meant to move toward the target, and recalibrate against that inferred direction.

### Clutch as a segmentation signal

Each clutch release starts a new movement, which gives clean segment boundaries for analysis (submovements, overshoot, corrections). Clutch use is also a signal in itself: frequent re-clutching in one direction suggests the gain or the mapping range is too small.

### Dissatisfaction signals and what they update

| Behavioral signal | What it indicates | Parameter updated |
| --- | --- | --- |
| Cursor drifts while the hand is still | Uncorrected bias | Gyro bias |
| Repeated overshoot and return | Gain too high | Gain curve (as in AutoGain) |
| Many small corrections before a click | Gain too low at low speeds | Gain curve |
| Consistent correction on one axis when moving along the other | Cross-axis coupling | Rotation matrix |
| Jitter and oscillation around the target | Filter too weak or latency | Dead-zone and smoothing |

### Open research questions

- **Co-adaptation:** the user adapts to the system too. Adapting too fast looks to the user like instability. Direction: two time scales — bias fast (seconds), gain and rotation slow (minutes).
- **Telling intent from error:** a reversal can be a correction, or the user changing their mind. Each update needs a confidence model.
- **Transfer across tasks:** does a mouse calibration carry over to a car, with different dynamics and latency?

### Evaluation

- **Comparison:** fixed calibration vs. phase A only vs. A+B+C. Metrics: Fitts throughput, submovements per selection, convergence time, NASA-TLX.
- **Perturbation experiment:** mid-session, deliberately inject a bias, rotation, or gain change, and measure how long the system takes to recover. A clean, convincing test for a paper.

**Checkpoint 4:** phase A converges in ≤ 60 s; A+B+C clearly beats fixed calibration on throughput; recovery from a perturbation within < 2 minutes of use.

---

## Risks

| Risk | Likelihood | Mitigation |
| --- | --- | --- |
| Unstable co-adaptation (user and model "chase" each other) | High | Two time scales, capped update rate, rollback to last good calibration |
| Scope creep (mouse + touchpad + car) | High | Mouse only until CP4; car only as a transfer experiment |
| Student doesn't reach 10° from the wrist view | Medium | Reference frame (DeltaDorsal), more accurate teacher, restrict to 5 flexion angles |
| Latency too high on target hardware | Medium | MobileNet, quantization, lower resolution |
| External teacher loses occluded fingers | Low | Second camera, or WiLoR as teacher |

## Deliverables

- GitHub repo: fusion core in C++, training in Python.
- Demo video and Fitts results vs. a touchpad.
- A technical post at each checkpoint.
- A paper on the calibration protocol, targeting CHI or UIST.

## References

- Wu et al., *Back-Hand-Pose: 3D Hand Pose Estimation for a Wrist-worn Camera via Dorsum Deformation Network* (DorsalNet), UIST 2020 — https://www.ri.cmu.edu/publications/back-hand-pose-3d-hand-pose-estimation-for-a-wrist-worn-camera-via-dorsum-deformation-network
- Huang et al., *DeltaDorsal: Enhancing Hand Pose Estimation with Dorsal Features in Egocentric Views*, CHI 2026 — https://arxiv.org/abs/2601.15516
- Potamias et al., *WiLoR: End-to-end 3D Hand Localization and Reconstruction in-the-wild* — https://arxiv.org/abs/2409.12259
- Pavlakos et al., *Reconstructing Hands in 3D with Transformers* (HaMeR) — https://arxiv.org/abs/2312.05251
- MediaPipe Hand Landmarker — https://developers.google.com/edge/mediapipe/solutions/vision/hand_landmarker
- Lee et al., *AutoGain: Gain Function Adaptation with Submovement Efficiency Optimization* — https://arxiv.org/abs/1611.08154
- König et al., *Adaptive Pointing* — https://kops.uni-konstanz.de/server/api/core/bitstreams/8296f462-e601-479e-8563-7226e29ea971/content
- TraceRing (Tsinghua, 2026) — personalized IMU-ring pointing without explicit calibration — https://pi.cs.tsinghua.edu.cn/wp-content/uploads/2026/04/3772318.3790463.pdf
- Grammenos et al., *You are Sensing, but are you Biased? A User Unaided Sensor Calibration Approach for Mobile Sensing*, IMWUT 2018 — https://mobile-systems.cl.cam.ac.uk/papers/ubicomp2018-grammenos.pdf
