# Stage 1 — MediaPipe hand landmark stream

`hand_stream.py` reads a video source, runs MediaPipe Hand Landmarker (as is, unmodified) on every frame, and streams the 21 hand points per frame as JSON lines.

## Setup (macOS / Linux)

```bash
cd stage1_baseline
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

The model (`hand_landmarker.task`, ~7.5 MB) downloads to `models/` on the first run.

On macOS, the first webcam run asks for camera permission for your terminal app (System Settings → Privacy & Security → Camera).

## Run

```bash
# Webcam 0 with a preview window, JSON lines to stdout
python hand_stream.py --source 0 --preview

# Video file to a JSON-lines file
python hand_stream.py --source clip.mp4 --out runs/clip.jsonl

# Webcam to UDP, consumed by another process
python hand_stream.py --source 0 --out udp://127.0.0.1:5005
python udp_listen.py --port 5005          # in a second terminal

# Network stream (RTSP / HTTP MJPEG, e.g. an ESP32-CAM) to two sinks
python hand_stream.py --source http://<esp32-ip>:81/stream --out stdout --out udp://127.0.0.1:5005

# Webcam, also saving the raw frames for later re-runs (Stage 1b)
python hand_stream.py --source 0 --out runs/s1.jsonl --save-video runs/s1.mkv
```

`--save-video` saves every frame as fed to the model (after `--flip`, without the preview overlay). Frame *i* of the video is `"frame": i` in the JSON stream, even with `--skip-empty`. A sidecar `<video>.frames.csv` gives `frame,t_ms,wall_ms` per frame, because a live camera's real frame rate drifts from the container's nominal fps. Formats: `.mkv` = lossless FFV1 (use for evaluation; large files), `.avi` = MJPG, `.mp4` = mp4v (both lossy).

`--mode landmarks` (Stage 1b, parked for now) skips the palm detector and runs only the landmark model on the whole frame, letterboxed to 224×224; each hand then also carries `presence`. Default is `--mode full`.

Useful flags: `--num-hands 2`, `--flip` (mirror), `--skip-empty` (only frames with a hand), `--width/--height` (camera resolution), `--max-frames N`, `--min-detection/--min-presence/--min-tracking`.

## Output

One JSON object per frame:

```json
{"frame": 42, "t_ms": 1400, "wall_ms": 1765700000123, "latency_ms": 11.8, "w": 1280, "h": 720,
 "hands": [{"handedness": "Right", "score": 0.97,
            "image":  [[x, y, z], ...],
            "pixels": [[u, v], ...],
            "world":  [[x, y, z], ...]}]}
```

- `image`: 21 points, x/y normalized to the frame, z = relative depth (wrist ≈ 0, smaller = closer to camera).
- `pixels`: the same points in pixels.
- `world`: 21 points in metres, origin near the hand's centre. Use these for joint angles.
- `t_ms`: video time for files, time since start for live sources. `wall_ms`: Unix time when the result was produced (for syncing with the IMU stream).

Landmark order: 0 wrist · 1–4 thumb (CMC, MCP, IP, tip) · 5–8 index (MCP, PIP, DIP, tip) · 9–12 middle · 13–16 ring · 17–20 pinky.

## Notes

- Runs in MediaPipe's `VIDEO` mode: synchronous, every frame processed, palm detection re-run only when tracking is lost.
- No fisheye undistortion yet; add it before the model once the wrist camera is calibrated (Stage 1, step 2).
