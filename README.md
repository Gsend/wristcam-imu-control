# wristcam-imu-control

Controlling a mouse cursor or an RC car from a smartwatch: a wide-angle wrist camera tracks finger pose, the watch IMU tracks wrist orientation, and the sensor-to-output calibration is learned from user behavior.

See [PLAN.md](PLAN.md) for stages, checkpoints and risks.

## Layout (planned)

- `stage1_baseline/` — MediaPipe evaluation from the wrist viewpoint
- `stage2_model/` — dataset tools and student model training (Python)
- `stage3_fusion/` — ESKF fusion core (C++)
- `stage4_calibration/` — co-adaptive calibration protocol
