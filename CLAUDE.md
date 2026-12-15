# CLAUDE.md — wristcam-imu-control

Context for Claude Code. Read `PLAN.md` for the full plan, stages and checkpoints.

## Project

Control a mouse cursor (later an RC car) from the wrist: a wide-angle camera on the watch strap tracks finger pose; the watch gyro/accelerometer (IMU) tracks forearm orientation. The sensor-to-output calibration is **learned from user behavior** (co-adaptive calibration, Stage 4 — the research core).

Owner: Gilad — CV/ML engineer (segmentation, 6-DoF tracking, signal processing; little sensor-fusion or electronics experience). Prefers short, concise answers. Mac (Apple Silicon) is the main dev machine.

## Decisions so far

- **One camera to start, palm side of the strap**: pod ~1.2–1.5 cm off the skin, tilted ~15° toward the palm, **~160° fisheye**. Second camera (back of wrist) deferred.
- Rationale (rough 2-D ray-trace model): palm camera sees fingers directly in common poses; back-of-wrist camera loses fingers once they curl. Two cameras still leave a gap at wrist extension + curled fingers.
- **Blind zone = "clutch" command**: wrist bent back with fingers out of view freezes the cursor / stops the car; release resumes control. Also used to segment movements in Stage 4.
- **Command vocabulary**: only well-seen poses — neutral/slightly flexed wrist with pinch, tap, point, light fist, single-finger flexion.
- **Labels/targets are joint angles** (15–20 angles from MediaPipe `world_landmarks`), so no 6-DoF extrinsic calibration between a teacher camera and the wrist camera is needed.
- Stage 2 (if MediaPipe fails from the wrist view): teacher–student — MediaPipe on an external camera labels the wrist-camera frames; student = frozen backbone (DINOv2/v3-S or MobileNetV4) + neutral reference frame (DeltaDorsal idea) + small temporal head; loss `1 - cos(Δθ)`.
- Stage 3: ESKF — gyro propagates wrist orientation, accelerometer corrects tilt; camera angles interpolated to IMU rate.
- Stage 4: pursuit-tracking initial calibration → shared-control handover (α decays) → learning from corrections in free use. Analogue of CLDA / ReFIT-KF in BCI (references not yet verified).

## Hardware

- **Ordered**: ELP OV2710 USB UVC camera module, L170 lens option (~156°), 640×480 @ 100 fps, M12 lens (must be **refocused for ~10 cm** — factory focus is far). Arrives ~Dec 29 – Jan 2.
- Until then: the Mac's built-in webcam.
- Later wireless option: ESP32-S3 + OV2640/OV5640 with a wide lens, MJPEG HTTP stream.

## Code

- `stage1_baseline/hand_stream.py` — runs MediaPipe Hand Landmarker (unmodified, `VIDEO` mode) on a camera index / video file / stream URL; emits one JSON line per frame with 21 points as `image` (normalized), `pixels`, `world` (metres), plus `t_ms`, `wall_ms`, `latency_ms`. Sinks: `stdout`, `.jsonl` file, `udp://host:port` (repeat `--out`). `--preview` draws the skeleton. `--save-video x.mkv` saves the raw frames (lossless FFV1; `.avi`/`.mp4` lossy) plus `x.mkv.frames.csv` (frame, t_ms, wall_ms) for re-running Stage 1b on the same frames.
- `stage1_baseline/udp_listen.py` — minimal UDP consumer.
- `watch_app/` — WristMouse Wear OS app (Kotlin) for the Galaxy Watch8: streams gyro + linear acceleration (~100 Hz) over UDP to the Mac (`type,timestamp_ns,x,y,z` lines, port 5005). See `watch_app/README.md` for build, packet format and known issues (pending: bind socket to Wi-Fi). Original Android Studio project still at `~/AndroidStudioProjects/WristMouse`.
- `watch_app/receive.py` — Mac receiver: gyro → cursor velocity (pyautogui). This is the Stage 3/4 starting point.
- `hand_stream.py` was tested only with a mocked model (the cloud sandbox could not download the `.task` file) — **first real run on the Mac is pending**.

Run:

```bash
cd stage1_baseline
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python hand_stream.py --source 0 --preview --skip-empty
```

- `--mode landmarks` (landmark model only, whole frame, no palm detection) exists but is **parked**: first look on a webcam clip gave 38% detection vs 68% for full, 16 ms vs 12 ms. Needs `ai-edge-litert==1.3.0`.

## Decisions (2026-12-14)

- **Work with the full MediaPipe pipeline (`--mode full`) for now.** Speed-ups (fixed crop, threading, the live loop running at only ~10 fps with `--save-video` at 1280×720, probably FFV1 encoding) are deferred.

## Next steps

1. First real run of `hand_stream.py` on the webcam; fix any issues.
2. Fisheye calibration script (checkerboard, `cv2.fisheye`) + undistortion hook in `hand_stream.py`, ready for the ELP camera.
3. Joint-angle computation from `world` landmarks (15–20 angles), One Euro filtering.
4. Stage 1a evaluation (full pipeline, unmodified MediaPipe): latency/FPS, wrist-view vs. side-view accuracy on the command poses, clutch-detection reliability, pod height/tilt test. Save raw video of every session.
5. Stage 1b (separate, after 1a): landmark `.tflite` only on a fixed crop, no palm detection; re-run on the 1a recordings and compare.

## Notes

- The repo was created in a cloud session; the Mac folder may not have `git init` yet. If not: `git init -b main && git add -A && git commit -m "Initial commit"`.
- A Hebrew version of the plan exists as a Claude doc: https://claude.ai/artifact/Mw1bgSMNFkVETS6HG24jUY
