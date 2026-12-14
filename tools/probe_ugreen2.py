# -*- coding: utf-8 -*-
"""探测绿联 2B89:0043 各集合可打开性与自发上报/feature 回包（只读，不盲写）。"""
import hid, time

entries = [e for e in hid.enumerate(0, 0) if (e.get("vendor_id") or 0) == 0x2B89]
for e in entries:
    tag = f"MI_{e.get('interface_number')} up={e.get('usage_page'):04X} u={e.get('usage'):04X}"
    dev = hid.device()
    try:
        dev.open_path(e["path"])
        dev.set_nonblocking(True)
        print(f"[打开成功] {tag}")
        # 读自发 input 帧
        frames = []
        for _ in range(6):
            r = dev.read(64)
            if r:
                frames.append(bytes(r).hex())
            time.sleep(0.1)
        print(f"  input 自发帧: {frames if frames else '无'}")
        # 尝试 feature 读取（reportId 0 / 1）
        for rid in (0, 1):
            try:
                f = dev.get_feature_report(rid, 65)
                print(f"  feature rid={rid}: {bytes(f).hex()}")
            except OSError as ex:
                print(f"  feature rid={rid}: 失败 {type(ex).__name__}")
        dev.close()
    except OSError as ex:
        print(f"[打开失败] {tag}  {type(ex).__name__}: {str(ex)[:50]}")
    print("-" * 50)
