# -*- coding: utf-8 -*-
"""严格按官方 Web HUB 封装探测迈从 3837:3033 键盘电量。

官方 readCommand（无线）流程：
  sa = wirelessCommand = "13 4a 01 00 ..."（19 字节）
  crc16 = 各字节十六进制求和，取低 8 位
  data  = sa 字节 + [crc]
  sendReport(reportId=19, data)
  回包重组后，wirelessParser（不跳 space0）取 pa[0] 为电量；
  原始 HID 帧数据区从下标 4 开始，末字节为 crc。

本脚本遍历可写集合，按官方封装发帧，打印回包原始字节与候选电量字节。
"""
import time

import hid

VID, PID = 0x3837, 0x3033
REPORT_ID = 0x13


def hx(d):
    return " ".join(f"{b:02X}" for b in d)


def build_request():
    sa = [0x13, 0x4A, 0x01] + [0] * 16
    crc = sum(sa) & 0xFF
    data = bytes(sa + [crc])
    # hidapi write：buf[0]=report id，buf[1:]=data
    return bytes([REPORT_ID]) + data, crc


def exchange(dev, request, rounds=8):
    dev.write(request)
    time.sleep(0.15)
    out = []
    for _ in range(rounds):
        try:
            r = dev.read(64)
        except OSError:
            break
        if r:
            out.append(r)
    return out


def main():
    entries = [e for e in hid.enumerate(VID, PID)]
    print(f"在线集合：{len(entries)}")
    request, crc = build_request()
    print(f"crc=0x{crc:02X}  请求帧: {hx(request)}\n")

    for e in entries:
        dev = hid.device()
        try:
            dev.open_path(e["path"])
            dev.set_nonblocking(True)
        except OSError as ex:
            print(f"MI_{e.get('interface_number')} UP={e.get('usage_page')} 打开失败: {ex}")
            continue

        print(f"=== MI_{e.get('interface_number')} UP={e.get('usage_page')} Usage={e.get('usage')} ===")
        replies = exchange(dev, request)
        if not replies:
            print("  （无回包）")
        for i, r in enumerate(replies):
            print(f"  帧#{i}({len(r)}): {hx(r)}")
            if len(r) > 4:
                print(f"    候选：下标4={r[4]}  下标0={r[0]}  下标6={r[6] if len(r)>6 else '-'}")
        try:
            dev.close()
        except OSError:
            pass
        print()


if __name__ == "__main__":
    main()
