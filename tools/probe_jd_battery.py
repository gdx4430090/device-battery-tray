# -*- coding: utf-8 -*-
"""贱驴 362D:D028 电量帧探测：按官方 bundle 还原的命令 A7 31 逐集合发送并监听回包。"""
import time
import hid

VID, PID = 0x362D, 0xD028

# 官方帧：reportId=0，data[0]=0xA7(167)，data[1]=0x31(49)，其余 0，共 32 字节数据
def build_write(size: int) -> bytes:
    data = bytearray(32)
    data[0] = 0xA7
    data[1] = 0x31
    buf = bytearray(size)
    buf[1:1 + len(data)] = data
    return bytes(buf)


def main():
    seen = set()
    for e in hid.enumerate(VID, PID):
        key = e["path"]
        if key in seen:
            continue
        seen.add(key)
        label = f"MI={e['interface_number']} 0x{e['usage_page']:04X}:0x{e['usage']:04X}"
        dev = hid.device()
        try:
            dev.open_path(key)
            dev.set_nonblocking(True)
            for size in (65, 33):
                buf = build_write(size)
                try:
                    written = dev.write(buf)
                except OSError as ex:
                    print(f"{label}  write({size}) 异常: {ex}")
                    continue
                time.sleep(0.15)
                frames = []
                for _ in range(8):
                    r = dev.read(64)
                    if r:
                        frames.append(bytes(r))
                hit = [f for f in frames if len(f) >= 2 and f[0] == 0xA7 and f[1] == 0x31]
                if hit:
                    print(f"\n{label}  size={size} 命中 A7 31：")
                    for f in hit:
                        print("   ", f.hex(" "))
                else:
                    print(f"{label}  size={size}  无 A7 31 回包（收到 {len(frames)} 帧）")
        except OSError as ex:
            print(f"{label}  打开失败: {ex}")
        finally:
            try:
                dev.close()
            except OSError:
                pass


if __name__ == "__main__":
    main()
