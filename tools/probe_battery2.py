# -*- coding: utf-8 -*-
"""对照官方 Web HUB 命令帧探测迈从 3837:3033 键盘电量。

官方 getBattery（无线）：
  report id 0x13，payload 4a 01 00 00 ...（19 字节）
  回包 wirelessParser：跳 6 字节 space0，下标 6 = batteryLevel。
本脚本依次尝试无线帧 / 有线帧，打印回包原始字节与各候选字节值，
对照官方页面读数定位真正电量字节。只读，不改配置。
"""
import time

import hid

VID, PID = 0x3837, 0x3033


def hx(d):
    return " ".join(f"{b:02X}" for b in d)


def exchange(dev, request, rounds=8):
    dev.write(request)
    time.sleep(0.15)
    out = []
    for _ in range(rounds):
        r = dev.read(64)
        if r:
            out.append(r)
    return out


def show(tag, replies):
    print(f"\n### {tag}")
    for i, r in enumerate(replies):
        print(f"  回包#{i}({len(r)}): {hx(r)}")
        if len(r) > 6:
            cands = {6: r[6], 5: r[5], 8: r[8], 9: r[9], 4: r[4], 7: r[7]}
            print("  候选字节:", {k: f"{v}({v & 0x7F})" for k, v in cands.items()})


def main():
    entries = [e for e in hid.enumerate(VID, PID)]
    if not entries:
        print("设备未在线。")
        return
    entry = next((e for e in entries if (e.get("usage_page"), e.get("usage")) == (1, 0)), None)
    if entry is None:
        print("未找到集合 (1,0)。")
        return

    dev = hid.device()
    dev.open_path(entry["path"])
    dev.set_nonblocking(True)

    # 无线 getBattery：report id 0x13，4a 01 + 0 填充
    wireless = bytes([0x13, 0x4A, 0x01]) + bytes(16)
    show("无线帧 13 4A 01 ...", exchange(dev, wireless))

    # 有线 getBattery：06 87 00 00 01 00 02 00 + 0 填充
    wired = bytes.fromhex("06 87 00 00 01 00 02 00") + bytes(56)
    show("有线帧 06 87 ...", exchange(dev, wired))

    dev.close()


if __name__ == "__main__":
    main()
