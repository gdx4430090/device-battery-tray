# -*- coding: utf-8 -*-
"""HID 报文探测脚本（只读诊断，不写设备配置）。

目标：
  1. 列出在线 HID 设备的接口 / 用途页 / 用途；
  2. 对迈从 3837:3033 尝试 K99 V3 已知协议读取电量；
  3. 对贱驴 362D:D028 的私有集合抓 input / feature 原始帧，供逆向对照。

运行：python probe.py
"""
import time
import hid

TARGETS = {
    (0x3837, 0x3033): "迈从 G76 V2 键盘",
    (0x362D, 0xD028): "贱驴 RSR7 Ultra 鼠标",
}


def hex_dump(data):
    return " ".join(f"{b:02X}" for b in data)


def list_collections():
    groups = {}
    for e in hid.enumerate(0, 0):
        key = (e.get("vendor_id") or 0, e.get("product_id") or 0)
        groups.setdefault(key, []).append(e)
    return groups


def read_mchose_k99v3(entry):
    """K99 V3 协议：output 00 55 03 00 38 38 + 0 填充；回复 aa 03，byte8=电量。"""
    request = bytes.fromhex("00 55 03 00 38 38") + bytes(59)
    dev = hid.device()
    try:
        dev.open_path(entry["path"])
    except OSError as e:
        print(f"  [迈从] 打开失败: {e}")
        return None

    level = None
    try:
        dev.set_nonblocking(True)
        for attempt in range(4):
            written = dev.write(request)
            if written != len(request):
                print(f"  [迈从] 写入短帧 ({written}/{len(request)})")
            time.sleep(0.12)
            for _ in range(8):
                resp = dev.read(64)
                if not resp:
                    continue
                print(f"  [迈从] 回包: {hex_dump(resp)}")
                if len(resp) >= 9 and resp[0] == 0xAA and resp[1] == 0x03:
                    cand = resp[8]
                    if 0 <= cand <= 100:
                        level = cand
                        print(f"  [迈从] >>> 电量解析: {level}%")
        if level is None:
            print("  [迈从] 未收到 aa 03 电量回复（设备休眠或协议不符）")
    except OSError as e:
        print(f"  [迈从] 读取异常: {e}")
    finally:
        try:
            dev.close()
        except OSError:
            pass
    return level


def probe_jamesdonkey(entry, listen_seconds=8.0):
    """对贱驴集合抓原始 input 帧，并遍历常见 feature report id 读回。"""
    dev = hid.device()
    try:
        dev.open_path(entry["path"])
    except OSError as e:
        print(f"  [贱驴] 打开失败 MI_{entry.get('interface_number')}: {e}")
        return

    tag = (f"MI_{entry.get('interface_number')} "
           f"UP={entry.get('usage_page')}:{entry.get('usage')}")
    try:
        dev.set_nonblocking(True)
        # 1) 监听 input 帧（期间请移动鼠标 / 按按键）
        deadline = time.monotonic() + listen_seconds
        frames = 0
        while time.monotonic() < deadline:
            resp = dev.read(64)
            if resp:
                frames += 1
                print(f"  [贱驴] input {tag}: {hex_dump(resp)}")
            time.sleep(0.02)
        if frames == 0:
            print(f"  [贱驴] {tag} 无主动 input 上报")

        # 2) 遍历常见 feature report id 读回（读操作，不改配置）
        for rid in range(0, 9):
            try:
                feat = dev.get_feature_report(rid, 65)
                if feat:
                    print(f"  [贱驴] feature id={rid} {tag}: {hex_dump(feat)}")
            except OSError:
                pass
    except OSError as e:
        print(f"  [贱驴] 异常 {tag}: {e}")
    finally:
        try:
            dev.close()
        except OSError:
            pass


def main():
    groups = list_collections()
    for key, entries in groups.items():
        if key not in TARGETS:
            continue
        print(f"\n=== {TARGETS[key]}  {key[0]:04X}:{key[1]:04X} ===")
        for e in entries:
            print(f"  MI_{e.get('interface_number')} UP={e.get('usage_page')} "
                  f"Usage={e.get('usage')} str='{e.get('product_string') or ''}'")

        if key == (0x3837, 0x3033):
            # K99V3 选 collection (1, 0)，interface 1
            cand = [e for e in entries
                    if (e.get("usage_page"), e.get("usage")) == (1, 0)]
            if cand:
                read_mchose_k99v3(cand[0])
            else:
                print("  [迈从] 未找到 collection (1,0)")

        if key == (0x362D, 0xD028):
            # 鼠标主集合 + 私有候选集合；监听期间请移动鼠标、按按键
            targets = [e for e in entries
                       if (e.get("usage_page") or 0) >= 0xFF00
                       or e.get("usage_page") == 0x8C
                       or (e.get("usage_page"), e.get("usage")) == (1, 2)]
            for e in targets:
                probe_jamesdonkey(e, listen_seconds=6.0)


if __name__ == "__main__":
    main()
