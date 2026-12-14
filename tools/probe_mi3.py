# -*- coding: utf-8 -*-
"""聚焦 MI_3（0xFF70:0x71）长监听迈从键盘 getBattery 响应。

官方无线 getBattery：report id 0x13，data 命令 13 4a 01 00.. + crc；
设备先回 ACK 帧（commonParser 头：commandParams/total/current），
电量数据帧随后到达。本脚本重复询问并长监听，打印全部原始帧。
"""
import time

import hid

VID, PID = 0x3837, 0x3033
TARGET_UP, TARGET_USAGE = 0xFF70, 0x71


def hx(d):
    return " ".join(f"{b:02X}" for b in d)


def build_request():
    sa = [0x13, 0x4A, 0x01] + [0] * 16
    crc = sum(sa) & 0xFF
    return bytes([0x13]) + bytes(sa + [crc])


def main():
    entries = [e for e in hid.enumerate(VID, PID)]
    target = next((e for e in entries
                   if e.get("usage_page") == TARGET_UP and e.get("usage") == TARGET_USAGE), None)
    if target is None:
        print("未找到 MI_3 集合。")
        return

    dev = hid.device()
    dev.open_path(target["path"])
    dev.set_nonblocking(True)
    request = build_request()
    print(f"请求帧: {hx(request)}\n")

    for round_no in range(3):
        print(f"===== 第 {round_no + 1} 次询问 =====")
        try:
            dev.write(request)
        except OSError as ex:
            print("  write 失败:", ex)
        deadline = time.monotonic() + 4
        n = 0
        while time.monotonic() < deadline:
            try:
                r = dev.read(64)
            except OSError:
                break
            if r:
                n += 1
                print(f"  帧#{n}: {hx(r)}")
            else:
                time.sleep(0.05)
        if n == 0:
            print("  （无回包）")
        time.sleep(0.5)

    dev.close()


if __name__ == "__main__":
    main()
