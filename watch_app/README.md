# watch_app — WristMouse (Galaxy Watch8 sensor streamer)

Wear OS app (Kotlin) that streams the watch IMU to the Mac over Wi-Fi UDP.
Copied from `~/AndroidStudioProjects/WristMouse` (that folder is still the working Android Studio project).

- Watch: Samsung Galaxy Watch8 (SM-L705F, API 36). Package `com.example.wristmouse`.
- Sensors: `TYPE_GYROSCOPE` (rad/s) and `TYPE_LINEAR_ACCELERATION` (m/s²), `SENSOR_DELAY_FASTEST` (~100 Hz each).
- Packet: UDP to `MAC_IP:5005` (set in `MainActivity.kt`), ~10 samples per packet, one sample per line:
  `type,timestamp_ns,x,y,z` — `type` is `g` (gyro) or `a` (linear acceleration); timestamp is `SensorEvent.timestamp`.
- Mac receiver: `receive.py` (gyro → cursor velocity via pyautogui). Needs Terminal allowed under Privacy & Security → Accessibility.

## Build and install

```bash
export JAVA_HOME="/Applications/Android Studio.app/Contents/jbr/Contents/Home"
cd watch_app            # or ~/AndroidStudioProjects/WristMouse
./gradlew assembleDebug
adb -s <watch-ip>:<port> install -r app/build/outputs/apk/debug/app-debug.apk
adb -s <watch-ip>:<port> shell am start -n com.example.wristmouse/.MainActivity
```

## Known issues / lessons

- Wireless debugging drops when the watch sleeps: re-pair/reconnect with the new port.
- `SENSOR_DELAY_FASTEST` needs `HIGH_SAMPLING_RATE_SENSORS` permission in the manifest (else crash).
- UDP only arrived with the phone's Bluetooth off (traffic routed via the phone). Pending fix: bind the socket to Wi-Fi with `ConnectivityManager.requestNetwork` (TRANSPORT_WIFI).
- `MAC_IP` is hard-coded; update it when the Mac's IP changes.
