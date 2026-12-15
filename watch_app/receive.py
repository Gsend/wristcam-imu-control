import socket, pyautogui
pyautogui.FAILSAFE = False
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.bind(("", 5005))
GAIN, DEAD, a = 15, 0.05, 0.3
vx = vy = 0.0
print("listening on 5005…")
while True:
    for line in s.recv(4096).decode().splitlines():
        typ, t, x, y, z = line.split(",")
        if typ != "g":
            continue
        gx, gz = float(x), float(z)
        gx = 0 if abs(gx) < DEAD else gx
        gz = 0 if abs(gz) < DEAD else gz
        vx = a * (-gz * GAIN) + (1 - a) * vx
        vy = a * (-gx * GAIN) + (1 - a) * vy
        pyautogui.moveRel(vx, vy, _pause=False)
