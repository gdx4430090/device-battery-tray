# -*- coding: utf-8 -*-
"""枚举当前 HID，重点打印绿联 2B89:0043 的全部可读字段。"""
import hid

TARGET = 0x2B89
entries = list(hid.enumerate(0, 0))
print(f"共枚举 {len(entries)} 个 HID 集合\n")

ug = [e for e in entries if (e.get("vendor_id") or 0) == TARGET]
print(f"=== 绿联 2B89 在线集合：{len(ug)} ===\n")
for e in ug:
    for k in ("vendor_id", "product_id", "interface_number", "usage_page", "usage",
              "bus_type", "release_number", "manufacturer_string", "product_string",
              "serial_number", "path"):
        v = e.get(k)
        print(f"  {k:20}: {v}")
    print("  " + "-" * 40)

if not ug:
    print("（当前未枚举到 2B89 设备）\n")

print("=== 全部在线设备概览 ===")
for e in entries:
    vid = e.get("vendor_id") or 0
    pid = e.get("product_id") or 0
    print(f"  {vid:04X}:{pid:04X}  int={e.get('interface_number')}  "
          f"up={e.get('usage_page'):04X} u={e.get('usage'):04X}  "
          f"manuf={e.get('manufacturer_string')!r} prod={e.get('product_string')!r}")
