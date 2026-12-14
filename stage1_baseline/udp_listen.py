#!/usr/bin/env python3
"""Minimal consumer for hand_stream.py's UDP output.

    python udp_listen.py --port 5005

Prints the frame number, latency and the wrist + index-tip coordinates of the first hand.
Use it as a starting point for the fusion / control code.
"""
import argparse
import json
import socket

ap = argparse.ArgumentParser()
ap.add_argument("--host", default="127.0.0.1")
ap.add_argument("--port", type=int, default=5005)
args = ap.parse_args()

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind((args.host, args.port))
print(f"Listening on udp://{args.host}:{args.port}")
while True:
    data, _ = sock.recvfrom(65535)
    msg = json.loads(data)
    if not msg["hands"]:
        print(f"frame {msg['frame']:6d}  no hand")
        continue
    hand = msg["hands"][0]
    wrist, tip = hand["pixels"][0], hand["pixels"][8]
    print(f"frame {msg['frame']:6d}  {msg['latency_ms']:5.1f} ms  {hand['handedness']}  "
          f"wrist=({wrist[0]:.0f},{wrist[1]:.0f})  index_tip=({tip[0]:.0f},{tip[1]:.0f})")
