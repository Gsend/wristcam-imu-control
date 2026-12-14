#!/usr/bin/env python3
"""Stream MediaPipe hand landmarks (21 points per hand) from any video source.

Reads frames from a webcam, a video file or a stream URL, runs MediaPipe's
Hand Landmarker on each frame, and emits one JSON object per frame to one or
more sinks: stdout, a JSON-lines file, or UDP datagrams.

Examples:
    python hand_stream.py --source 0 --preview                      # webcam 0, print to stdout
    python hand_stream.py --source clip.mp4 --out runs/clip.jsonl    # file -> file
    python hand_stream.py --source 0 --out udp://127.0.0.1:5005      # webcam -> UDP
    python hand_stream.py --source rtsp://cam.local/stream --out stdout --out udp://127.0.0.1:5005
    python hand_stream.py --source 0 --out runs/s1.jsonl --save-video runs/s1.avi   # also keep the raw frames

--mode landmarks skips the palm detector and runs only the landmark model on the whole frame,
letterboxed to the model input (Stage 1b reference, no crop). Same output format; each hand also
carries "presence" (the landmark model's hand-presence score, null in --mode full).

--save-video writes every frame exactly as fed to the model (after --flip, without the preview
overlay), so the recording can be re-run later (e.g. Stage 1b fixed crop). Frame i of the video is
"frame": i in the JSON stream. A sidecar <video>.frames.csv gives t_ms and wall_ms for every frame,
since a live camera's real frame rate is not constant.

Output message (one per frame, JSON):
    {
      "frame": 42,                 # frame index from start
      "t_ms": 1400,                # frame timestamp (video time for files, wall clock for live sources)
      "wall_ms": 1765700000123,    # wall-clock time when the result was produced (unix ms)
      "latency_ms": 11.8,          # inference time for this frame
      "w": 1280, "h": 720,         # frame size in pixels
      "hands": [
        {
          "handedness": "Right", "score": 0.97,
          "presence": 0.99,            # --mode landmarks only (null in --mode full)
          "image": [[x, y, z], ...],   # 21 points, x/y normalized to [0, 1] of the frame, z relative depth (wrist = 0)
          "pixels": [[u, v], ...],     # 21 points in pixel coordinates
          "world": [[x, y, z], ...]    # 21 points in metres, origin at the hand's centre (MediaPipe world landmarks)
        }
      ]
    }

Landmark order (MediaPipe): 0 wrist; 1-4 thumb CMC, MCP, IP, tip; 5-8 index MCP, PIP, DIP, tip;
9-12 middle; 13-16 ring; 17-20 pinky.
"""
from __future__ import annotations

import argparse
import json
import socket
import sys
import time
import urllib.request
import zipfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np

import cv2
import mediapipe as mp
from mediapipe.tasks.python import BaseOptions, vision

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
    "hand_landmarker/float16/latest/hand_landmarker.task"
)
DEFAULT_MODEL = Path(__file__).resolve().parent / "models" / "hand_landmarker.task"

# Pairs of landmark indices to draw the hand skeleton in the preview window.
SKELETON = [
    (0, 1), (1, 2), (2, 3), (3, 4),
    (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12),
    (9, 13), (13, 14), (14, 15), (15, 16),
    (13, 17), (0, 17), (17, 18), (18, 19), (19, 20),
]


# ---------------------------------------------------------------- sinks

class StdoutSink:
    def send(self, line: str) -> None:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()

    def close(self) -> None:
        pass


class FileSink:
    def __init__(self, path: str) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.f = open(path, "w", encoding="utf-8")

    def send(self, line: str) -> None:
        self.f.write(line + "\n")

    def close(self) -> None:
        self.f.close()


class UdpSink:
    """One JSON message per datagram. Keep it on localhost or a LAN: UDP may drop packets."""

    def __init__(self, host: str, port: int) -> None:
        self.addr = (host, port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send(self, line: str) -> None:
        self.sock.sendto(line.encode("utf-8"), self.addr)

    def close(self) -> None:
        self.sock.close()


def make_sink(spec: str):
    if spec == "stdout":
        return StdoutSink()
    if spec.startswith("udp://"):
        host, port = spec[len("udp://"):].rsplit(":", 1)
        return UdpSink(host, int(port))
    return FileSink(spec)


# ---------------------------------------------------------------- helpers

def ensure_model(path: Path) -> Path:
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading hand landmarker model to {path} ...", file=sys.stderr)
    urllib.request.urlretrieve(MODEL_URL, path)
    return path


def open_source(src: str) -> tuple[cv2.VideoCapture, bool]:
    """Returns the capture and whether the source is live (camera or network stream)."""
    if src.isdigit():
        cap = cv2.VideoCapture(int(src))
        live = True
    else:
        cap = cv2.VideoCapture(src)
        live = "://" in src
    if not cap.isOpened():
        raise SystemExit(f"Could not open video source: {src}")
    return cap, live


VIDEO_CODECS = {".avi": "MJPG", ".mp4": "mp4v", ".mkv": "FFV1"}  # FFV1 = lossless, large files


class VideoRecorder:
    """Writes raw frames plus a per-frame timestamp sidecar. Opens lazily on the first frame."""

    def __init__(self, path: str, fps: float) -> None:
        self.path = Path(path)
        ext = self.path.suffix.lower()
        if ext not in VIDEO_CODECS:
            raise SystemExit(f"--save-video: unsupported extension '{ext}', use one of {sorted(VIDEO_CODECS)}")
        self.fourcc = cv2.VideoWriter_fourcc(*VIDEO_CODECS[ext])
        self.fps = fps
        self.writer = None
        self.ts = None

    def write(self, frame, frame_idx: int, t_ms: int, wall_ms: int) -> None:
        if self.writer is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            h, w = frame.shape[:2]
            self.writer = cv2.VideoWriter(str(self.path), self.fourcc, self.fps, (w, h))
            if not self.writer.isOpened():
                raise SystemExit(f"--save-video: could not open writer for {self.path}")
            self.ts = open(str(self.path) + ".frames.csv", "w", encoding="utf-8")
            self.ts.write("frame,t_ms,wall_ms\n")
        self.writer.write(frame)
        self.ts.write(f"{frame_idx},{t_ms},{wall_ms}\n")

    def close(self) -> None:
        if self.writer is not None:
            self.writer.release()
            self.ts.close()


# ---------------------------------------------------------------- landmark model only (Stage 1b)

def _load_interpreter(model_bytes: bytes):
    try:
        from ai_edge_litert.interpreter import Interpreter
    except ImportError:
        try:
            from tensorflow.lite import Interpreter  # fallback if LiteRT is unavailable
        except ImportError:
            raise SystemExit("--mode landmarks needs a TFLite runtime: pip install 'ai-edge-litert==1.3.0'")
    it = Interpreter(model_content=model_bytes)
    it.allocate_tensors()
    return it


class LandmarkOnly:
    """MediaPipe's hand landmark model without the palm detector, on the whole (letterboxed) frame.

    Mimics HandLandmarker's detect_for_video() and result shape so the rest of the pipeline is shared.
    Model outputs (hand_landmarks_detector.tflite): Identity = 21x3 landmarks in input pixels,
    Identity_1 = hand presence, Identity_2 = handedness (>0.5 = right), Identity_3 = 21x3 world
    landmarks in metres. Presence and handedness come out already in [0, 1].
    """

    TFLITE_NAME = "hand_landmarks_detector.tflite"

    def __init__(self, task_path: Path, min_presence: float) -> None:
        with zipfile.ZipFile(task_path) as z:
            self.it = _load_interpreter(z.read(self.TFLITE_NAME))
        inp = self.it.get_input_details()[0]
        assert inp["dtype"] == np.float32, inp
        self.in_idx = inp["index"]
        _, self.in_h, self.in_w, _ = inp["shape"]
        outs = {d["name"]: d for d in self.it.get_output_details()}
        expected = {"Identity": 63, "Identity_1": 1, "Identity_2": 1, "Identity_3": 63}
        for name, size in expected.items():
            assert name in outs and int(np.prod(outs[name]["shape"])) == size, (name, outs.keys())
        self.idx = {k: outs[k]["index"] for k in expected}
        self.min_presence = min_presence

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        pass

    def letterbox(self, rgb: np.ndarray):
        """Fit the whole frame into the model input, keeping aspect ratio. Returns input, scale, pad."""
        h, w = rgb.shape[:2]
        scale = min(self.in_w / w, self.in_h / h)
        nw, nh = round(w * scale), round(h * scale)
        pad_x, pad_y = (self.in_w - nw) // 2, (self.in_h - nh) // 2
        canvas = np.zeros((self.in_h, self.in_w, 3), np.float32)
        canvas[pad_y:pad_y + nh, pad_x:pad_x + nw] = cv2.resize(rgb, (nw, nh), interpolation=cv2.INTER_AREA) / 255.0
        return canvas, scale, pad_x, pad_y

    def detect_for_video(self, image, t_ms: int):
        rgb = image.numpy_view()
        h, w = rgb.shape[:2]
        x, scale, pad_x, pad_y = self.letterbox(rgb)
        self.it.set_tensor(self.in_idx, x[None])
        self.it.invoke()
        presence = float(self.it.get_tensor(self.idx["Identity_1"]).ravel()[0])
        empty = SimpleNamespace(hand_landmarks=[], handedness=[], hand_world_landmarks=[], presence=[])
        if presence < self.min_presence:
            return empty
        lm = self.it.get_tensor(self.idx["Identity"]).reshape(21, 3)
        world = self.it.get_tensor(self.idx["Identity_3"]).reshape(21, 3)
        right = float(self.it.get_tensor(self.idx["Identity_2"]).ravel()[0])
        # Input pixels -> frame pixels -> normalized; z uses the same scale as x (as MediaPipe does).
        pts = [SimpleNamespace(x=(px - pad_x) / scale / w, y=(py - pad_y) / scale / h, z=pz / scale / w)
               for px, py, pz in lm]
        wpts = [SimpleNamespace(x=float(a), y=float(b), z=float(c)) for a, b, c in world]
        cat = SimpleNamespace(category_name="Right" if right > 0.5 else "Left",
                              score=right if right > 0.5 else 1.0 - right)
        return SimpleNamespace(hand_landmarks=[pts], handedness=[[cat]],
                               hand_world_landmarks=[wpts], presence=[presence])


def make_landmarker(args, model: Path):
    if args.mode == "landmarks":
        defaults = {"num_hands": 1, "min_detection": 0.5, "min_tracking": 0.5}
        ignored = [k for k, v in defaults.items() if getattr(args, k) != v]
        if ignored:
            print(f"--mode landmarks ignores: {', '.join('--' + k.replace('_', '-') for k in ignored)}",
                  file=sys.stderr)
        return LandmarkOnly(model, args.min_presence)
    options = vision.HandLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(model)),
        running_mode=vision.RunningMode.VIDEO,  # synchronous, uses tracking between frames
        num_hands=args.num_hands,
        min_hand_detection_confidence=args.min_detection,
        min_hand_presence_confidence=args.min_presence,
        min_tracking_confidence=args.min_tracking,
    )
    return vision.HandLandmarker.create_from_options(options)


def to_message(result, frame_idx: int, t_ms: int, latency_ms: float, w: int, h: int) -> dict:
    hands = []
    presence = getattr(result, "presence", None)  # only set by LandmarkOnly
    for i, lms in enumerate(result.hand_landmarks):
        cat = result.handedness[i][0] if result.handedness else None
        world = result.hand_world_landmarks[i] if result.hand_world_landmarks else []
        hands.append({
            "handedness": cat.category_name if cat else None,
            "score": round(cat.score, 4) if cat else None,
            "presence": round(presence[i], 4) if presence else None,
            "image": [[round(p.x, 5), round(p.y, 5), round(p.z, 5)] for p in lms],
            "pixels": [[round(p.x * w, 1), round(p.y * h, 1)] for p in lms],
            "world": [[round(p.x, 5), round(p.y, 5), round(p.z, 5)] for p in world],
        })
    return {
        "frame": frame_idx,
        "t_ms": t_ms,
        "wall_ms": int(time.time() * 1000),
        "latency_ms": round(latency_ms, 2),
        "w": w,
        "h": h,
        "hands": hands,
    }


def draw(frame, msg: dict, fps: float) -> None:
    for hand in msg["hands"]:
        pts = [(int(u), int(v)) for u, v in hand["pixels"]]
        for a, b in SKELETON:
            cv2.line(frame, pts[a], pts[b], (0, 200, 0), 2, cv2.LINE_AA)
        for p in pts:
            cv2.circle(frame, p, 3, (0, 0, 255), -1, cv2.LINE_AA)
    cv2.putText(frame, f"{fps:5.1f} fps  {msg['latency_ms']:.1f} ms  hands={len(msg['hands'])}",
                (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2, cv2.LINE_AA)


# ---------------------------------------------------------------- main

def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", default="0", help="camera index (0, 1, ...), video file path, or stream URL")
    ap.add_argument("--out", action="append", default=None,
                    help="sink: 'stdout', a .jsonl file path, or udp://host:port. Repeat for several sinks.")
    ap.add_argument("--mode", choices=["full", "landmarks"], default="full",
                    help="full = MediaPipe palm detector + landmarks (Stage 1a); "
                         "landmarks = landmark model only on the whole frame, no palm detection (Stage 1b)")
    ap.add_argument("--model", type=Path, default=DEFAULT_MODEL, help="path to hand_landmarker.task")
    ap.add_argument("--num-hands", type=int, default=1)
    ap.add_argument("--min-detection", type=float, default=0.5, help="min hand detection confidence")
    ap.add_argument("--min-presence", type=float, default=0.5, help="min hand presence confidence")
    ap.add_argument("--min-tracking", type=float, default=0.5, help="min tracking confidence")
    ap.add_argument("--width", type=int, default=0, help="request camera width (live cameras only)")
    ap.add_argument("--height", type=int, default=0, help="request camera height (live cameras only)")
    ap.add_argument("--flip", action="store_true", help="mirror the image horizontally (selfie view)")
    ap.add_argument("--skip-empty", action="store_true", help="do not emit frames with no hand")
    ap.add_argument("--preview", action="store_true", help="show a window with the skeleton drawn")
    ap.add_argument("--save-video", default=None,
                    help="also save the raw frames to this file (.avi = MJPG, .mp4 = mp4v, .mkv = lossless FFV1)")
    ap.add_argument("--max-frames", type=int, default=0, help="stop after N frames (0 = run until the source ends)")
    args = ap.parse_args()

    sinks = [make_sink(s) for s in (args.out or ["stdout"])]
    model = ensure_model(args.model)

    cap, live = open_source(args.source)
    if live and args.width and args.height:
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, args.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, args.height)
    file_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    recorder = VideoRecorder(args.save_video, file_fps) if args.save_video else None

    frame_idx, last_t_ms = 0, -1
    t_start = time.monotonic()
    fps, t_prev = 0.0, time.monotonic()
    try:
        with make_landmarker(args, model) as landmarker:
            while True:
                ok, frame = cap.read()
                if not ok:
                    break
                if args.flip:
                    frame = cv2.flip(frame, 1)
                h, w = frame.shape[:2]

                # Timestamps must strictly increase in VIDEO mode.
                if live:
                    t_ms = int((time.monotonic() - t_start) * 1000)
                else:
                    t_ms = int(round(frame_idx * 1000.0 / file_fps))
                t_ms = max(t_ms, last_t_ms + 1)
                last_t_ms = t_ms

                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
                t0 = time.perf_counter()
                result = landmarker.detect_for_video(image, t_ms)
                latency_ms = (time.perf_counter() - t0) * 1000

                msg = to_message(result, frame_idx, t_ms, latency_ms, w, h)
                if recorder:
                    recorder.write(frame, frame_idx, t_ms, msg["wall_ms"])  # before the preview overlay
                if msg["hands"] or not args.skip_empty:
                    line = json.dumps(msg, separators=(",", ":"))
                    for s in sinks:
                        s.send(line)

                now = time.monotonic()
                fps = 0.9 * fps + 0.1 * (1.0 / max(now - t_prev, 1e-6)) if frame_idx else 0.0
                t_prev = now

                if args.preview:
                    draw(frame, msg, fps)
                    cv2.imshow("hand_stream (q to quit)", frame)
                    if cv2.waitKey(1) & 0xFF == ord("q"):
                        break

                frame_idx += 1
                if args.max_frames and frame_idx >= args.max_frames:
                    break
    except KeyboardInterrupt:
        pass
    finally:
        cap.release()
        if recorder:
            recorder.close()
        for s in sinks:
            s.close()
        if args.preview:
            cv2.destroyAllWindows()
        print(f"Processed {frame_idx} frames.", file=sys.stderr)


if __name__ == "__main__":
    main()
