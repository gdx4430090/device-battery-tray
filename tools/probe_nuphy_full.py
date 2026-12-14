# -*- coding: utf-8 -*-
"""完整 dump NuPhY A0/A1 回包全部字节，多次采样找稳定电量字节（四格≈80%）。"""
import time

import hid

VID, PID = 0x19F5, 0x1037


def hx(d):
    return " ".join(f"{b:02X}" for b in d)


def main():
    t = next(e for e in hid.enumerate(VID, PID)
             if e.get("usage_page") == 1 and e.get("usage") == 0)
    dev = hid.device()
    dev.open_path(t["path"])
    dev.set_nonblocking(True)

    for cmd, head in ((0xA0, [0x00, 0x20, 0x0E, 0x06, 0x06, 0x06]),
                      (0xA1, [0x00, 0x20, 0x0E, 0x06, 0x06, 0x06])):
        for sample in range(3):
            buf = bytearray(65)
            buf[0] = 0
            buf[1] = 0x55
            buf[2] = cmd
            for i, b in enumerate(head):
                buf[3 + i] = b
            dev.write(bytes(buf))
            time.sleep(0.15)
            for _ in range(10):
                r = dev.read(64)
                if r:
                    print(f"cmd {cmd:02X} #{sample}: {hx(r[:24])}")
                    break
                time.sleep(0.05)
        print()
    dev.close()


if __name__ == "__main__":
    main()
