# -*- coding: utf-8 -*-
"""复刻 NuPhY 抓包命令，Python 侧直读有线 19F5:1037 电量候选帧。"""
import time

import hid

VID, PID = 0x19F5, 0x1037


def hx(d):
    return " ".join(f"{b:02X}" for b in d)


def find_target():
    for e in hid.enumerate(VID, PID):
        if e.get("usage_page") == 1 and e.get("usage") == 0:
            return e
    return None


def query(dev, cmd, payload_head):
    buf = bytearray(65)
    buf[0] = 0  # report id
    buf[1] = 0x55
    buf[2] = cmd
    for i, b in enumerate(payload_head):
        buf[3 + i] = b
    dev.write(bytes(buf))
    time.sleep(0.15)
    got = []
    for _ in range(10):
        r = dev.read(64)
        if r:
            got.append(r)
        else:
            time.sleep(0.05)
    return got


def main():
    t = find_target()
    if t is None:
        print("未找到 19F5:1037 私有集合（MI_3）")
        return
    print("path:", t["path"].decode(errors="replace"))
    dev = hid.device()
    dev.open_path(t["path"])
    dev.set_nonblocking(True)

    for cmd, head in ((0xA0, [0x00, 0x20, 0x0E, 0x06, 0x06, 0x06]),
                      (0xA1, [0x00, 0x20, 0x0E, 0x06, 0x06, 0x06])):
        print(f"\n=== 查询 cmd {cmd:02X} ===")
        for r in query(dev, cmd, head):
            print("  回包:", hx(r[:20]))
            # 候选：位置 3 / 4 字节，低7位百分比 + bit7 充电
            for pos in (3, 4):
                if len(r) > pos:
                    b = r[pos]
                    print(f"    byte[{pos}]=0x{b:02X} -> 百分比={b & 0x7F} 充电={bool(b & 0x80)}")
    dev.close()


if __name__ == "__main__":
    main()
