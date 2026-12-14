# -*- coding: utf-8 -*-
"""迈从 3837:3033 电量协议对照探测（只读）。

同时尝试两套已有实现：
  A. K99V3 简版：请求 00 55 03 00 38 38，回包 reply[8]。
  B. GLW（G87/G7x V2）：命令 4 读 base、命令 5 读 profile，电量在 config[32]&0x7F。

打印两套回包的原始字节与候选百分比，便于对照官方页面读数定位真正电量字节。
运行：python probe_glw.py
"""
import time

import hid

VID, PID = 0x3837, 0x3033


def hx(data):
    return " ".join(f"{b:02X}" for b in data)


def find_collection(entries, up, usage):
    for e in entries:
        if (e.get("usage_page"), e.get("usage")) == (up, usage):
            return e
    return None


def glw_request(command, offset, length):
    payload = [0x55, command, 0, 0, length, offset & 255, offset >> 8, 0] + [0] * 56
    payload[3] = sum(payload[4:]) & 255
    return bytes(payload)


def exchange(dev, request, rounds=6):
    """写一帧后读多帧，返回最后一帧带 AA 头的回复。"""
    written = dev.write(request)
    time.sleep(0.12)
    replies = []
    for _ in range(rounds):
        resp = dev.read(64)
        if resp:
            replies.append(resp)
    return replies


def main():
    entries = [e for e in hid.enumerate(VID, PID)]
    if not entries:
        print("迈从 3837:3033 未在线。")
        return

    print(f"在线集合数：{len(entries)}")
    for e in entries:
        print(f"  MI_{e.get('interface_number')} UP={e.get('usage_page')} "
              f"Usage={e.get('usage')} str='{e.get('product_string') or ''}'")

    entry = find_collection(entries, 1, 0)
    if entry is None:
        print("未找到 collection (1,0)。")
        return

    dev = hid.device()
    try:
        dev.open_path(entry["path"])
        dev.set_nonblocking(True)
    except OSError as e:
        print(f"打开失败: {e}")
        return

    try:
        # ---- A. K99V3 简版 ----
        print("\n[A] K99V3 简版请求：00 55 03 00 38 38")
        req_a = bytes.fromhex("00 55 03 00 38 38") + bytes(59)
        for i, resp in enumerate(exchange(dev, req_a)):
            print(f"  回包#{i}: {hx(resp)}")
            if len(resp) >= 9:
                print(f"    reply[8] = {resp[8]}  ({resp[8] & 0x7F}%)")

        # ---- B. GLW 配置读取 ----
        print("\n[B] GLW 命令 4 读 base (offset 0, len 56)")
        base = None
        for i, resp in enumerate(exchange(dev, glw_request(4, 0, 56))):
            print(f"  回包#{i}: {hx(resp)}")
            if len(resp) >= 64 and resp[0] == 0xAA and resp[1] == 4:
                base = resp[8:8 + 56]
        if base is None:
            print("  GLW base 未收到 AA 04 回复。")
            return

        print(f"  base[0]={base[0]} slots={base[2:6]}")
        if base[0] not in range(4):
            print("  base[0] 不在 0..3，profile 解析存疑。")
        slots = base[2:6]
        profile = slots[base[0]] if sorted(slots) == [0, 1, 2, 3] else base[0]
        print(f"  active profile = {profile}")

        print("\n[B] GLW 命令 5 读 profile 前 56 字节")
        first = None
        for resp in exchange(dev, glw_request(5, 64 * profile, 56)):
            print(f"  回包: {hx(resp)}")
            if len(resp) >= 64 and resp[0] == 0xAA and resp[1] == 5:
                first = resp[8:8 + 56]
        print("\n[B] GLW 命令 5 读 profile 尾 8 字节")
        tail = None
        for resp in exchange(dev, glw_request(5, 64 * profile + 56, 8)):
            print(f"  回包: {hx(resp)}")
            if len(resp) >= 16 and resp[0] == 0xAA and resp[1] == 5:
                tail = resp[8:8 + 8]
        if first is None or tail is None:
            print("  GLW profile 未读全。")
            return

        config = first + tail
        print(f"\n  config[32] = 0x{config[32]:02X}  -> 电量 {config[32] & 0x7F}%  "
              f"(charging={bool(config[32] & 0x80)})")
        print("  config 前 40 字节:")
        print("  " + hx(config[:40]))
    finally:
        try:
            dev.close()
        except OSError:
            pass


if __name__ == "__main__":
    main()
