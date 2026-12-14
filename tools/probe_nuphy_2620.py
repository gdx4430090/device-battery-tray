# -*- coding: utf-8 -*-
"""摸底无线 dongle 19F5:2620：枚举接口、试有线 A0 命令、扫 feature、被动监听。"""
import time

import hid

VID, PID = 0x19F5, 0x2620


def hx(d):
    return " ".join(f"{b:02X}" for b in d)


def main():
    devs = hid.enumerate(VID, PID)
    print(f"枚举到 {len(devs)} 个接口：")
    for e in devs:
        print(f"  MI_{e['interface_number']} page=0x{e['usage_page']:04X} usage=0x{e['usage']:04X} "
              f"reportID={e.get('report_id', 0)} path={e['path'].decode(errors='ignore')}")

    mi3 = [e for e in devs if e.get("usage_page") == 1 and e.get("usage") == 0]
    if not mi3:
        print("\n无 MI_3 私有集合")
        return

    t = mi3[0]
    dev = hid.device()
    dev.open_path(t["path"])
    dev.set_nonblocking(True)
    print("\n--- 发有线 A0/A1 命令到 MI_3 ---")
    for cmd in (0xA0, 0xA1):
        buf = bytearray(65)
        buf[0] = 0
        buf[1] = 0x55
        buf[2] = cmd
        for i, b in enumerate([0x00, 0x20, 0x0E, 0x06, 0x06, 0x06]):
            buf[3 + i] = b
        n = dev.write(bytes(buf))
        print(f"  cmd {cmd:02X} write={n}")
        time.sleep(0.2)
        got = []
        for _ in range(12):
            r = dev.read(64)
            if r:
                got.append(r)
            time.sleep(0.05)
        if got:
            for g in got:
                print(f"    回包: {hx(g[:24])}")
        else:
            print("    无 input 回包")

    print("\n--- 被动监听 6 秒（看自发上报） ---")
    end = time.time() + 6
    n = 0
    while time.time() < end:
        r = dev.read(64)
        if r:
            n += 1
            print(f"  自发帧: {hx(r[:24])}")
        time.sleep(0.05)
    print(f"  自发帧总数={n}")
    dev.close()


if __name__ == "__main__":
    main()
