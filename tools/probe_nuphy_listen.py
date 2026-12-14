# -*- coding: utf-8 -*-
"""被动监听 NuPhY 19F5:2620 (Node 100 LP Dongle) 各集合主动上报帧。

不主动发命令，逐个打开在线集合，持续监听数秒，打印全部 input 帧原始字节。
"""
import time

import hid

VID, PID = 0x19F5, 0x1037
LISTEN_SECONDS = 8


def hx(d):
    return " ".join(f"{b:02X}" for b in d)


def main():
    entries = [e for e in hid.enumerate(VID, PID)]
    print(f"在线集合：{len(entries)}")
    for e in entries:
        print(f"  MI_{e.get('interface_number')} UP={e.get('usage_page')} "
              f"Usage={e.get('usage')} in={e.get('input_report_len')} "
              f"out={e.get('output_report_len')} feat={e.get('feature_report_len')}")

    for e in entries:
        dev = hid.device()
        try:
            dev.open_path(e["path"])
            dev.set_nonblocking(True)
        except OSError as ex:
            print(f"\nMI_{e.get('interface_number')} 打开失败: {ex}")
            continue

        print(f"\n=== 监听 MI_{e.get('interface_number')} "
              f"UP={e.get('usage_page')} Usage={e.get('usage')} ===")
        deadline = time.monotonic() + LISTEN_SECONDS
        n = 0
        while time.monotonic() < deadline:
            try:
                r = dev.read(64)
            except OSError:
                print("  （读取被系统占用，跳过）")
                break
            if r:
                n += 1
                print(f"  帧#{n}: {hx(r)}")
            else:
                time.sleep(0.05)
        if n == 0:
            print("  （无主动上报）")
        try:
            dev.close()
        except OSError:
            pass


if __name__ == "__main__":
    main()
