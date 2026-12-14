# -*- coding: utf-8 -*-
import hid

VID, PID = 0x362D, 0xD028
for e in hid.enumerate(VID, PID):
    print(f"MI={e['interface_number']}  usage_page=0x{e['usage_page']:04X}  usage=0x{e['usage']:04X}  "
          f"product={e.get('product_string','')}  path={e['path'][-40:]}")
