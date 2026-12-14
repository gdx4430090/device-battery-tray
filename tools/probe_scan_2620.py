# -*- coding: utf-8 -*-
"""扫描无线 dongle 2620 各命令码回包，定位电量字节。"""
import time

import hid

VID, PID = 0x19F5, 0x2620
CMDS = [0xEE, 0xFA, 0xFB, 0xA0, 0xA1, 0xB1, 0xB2, 0xB5, 0xB8, 0xBB, 0xC2]


def hx(d):
    return " ".join(f"{b:02X}" for b in d)


def main():
    t = next(e for e in hid.enumerate(VID, PID)
             if e.get("usage_page") == 1 and e.get("usage") == 0)
    dev = hid.device()
    dev.open_path(t["path"])
    dev.set_nonblocking(True)

    for cmd in CMDS:
        buf = bytearray(65)
        buf[0] = 0
        buf[1] = 0x55
        buf[2] = cmd
        for i, b in enumerate([0x00, 0x20, 0x0E, 0x06, 0x06, 0x06]):
            buf[3 + i] = b
        dev.write(bytes(buf))
        time.sleep(0.15)
        got = []
        for _ in range(10):
            r = dev.read(64)
            if r:
                got.append(r)
            time.sleep(0.05)
        if got:
            for g in got:
                print(f"{cmd:02X}: {hx(g[:24])}")
        else:
            print(f"{cmd:02X}: 无回包")
    dev.close()


if __name__ == "__main__":
    main()
