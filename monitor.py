# -*- coding: utf-8 -*-
"""外设电量桌面小工具（Python + hidapi + pystray，无第三方 GUI 依赖）。

能力：
  - 枚举本机在线 HID 设备，按 VID:PID 聚合成一台设备；
  - 过滤腾讯等虚拟总线；
  - 对已打通收发的设备读取电量（字节偏移未与官方页面校准时会标注“待校准”）；
  - 托盘常驻：刷新 / 打开日志明细 / 退出，定时自动刷新。

用法：
  python monitor.py --dump     # 只打印枚举与电量结果，不起托盘
  python monitor.py            # 启动托盘常驻
"""

import argparse
import ctypes
import ctypes.wintypes
import os
import sys
import threading
import time

import hid

# Windows HID 直调（feature report 通道；hidapi get_feature_report 长度不符时 read error）
_kernel32 = ctypes.windll.kernel32 if sys.platform == "win32" else None
_hid_dll = ctypes.windll.hid if sys.platform == "win32" else None
_GENERIC_RW = 0xC0000000
_FILE_SHARE_RW = 0x3
_OPEN_EXISTING = 3

import history
from devices import (
    KNOWN_DEVICES,
    IRRELEVANT_VID_PID,
    classify_usage,
    is_virtual,
    match_protocol,
)

REFRESH_INTERVAL = 30      # 秒；托盘后台自动刷新间隔（仅静默更新数据，不切换显示设备）
READ_ATTEMPTS = 4           # 电量查询重复次数（设备需重复询问）
READ_GAP = 0.12
READ_FRAMES = 8

# hidapi 总线类型（hid_bus_type）：0 未知 / 1 USB / 2 蓝牙 / 3 I2C / 4 SPI
BUS_LABELS = {0: "未知总线", 1: "USB（有线/2.4G）", 2: "蓝牙", 3: "I2C", 4: "SPI"}


def _bus_label(bus) -> str:
    try:
        return BUS_LABELS.get(int(bus), "未知总线")
    except (TypeError, ValueError):
        return "未知总线"


def _group_bus(g: dict):
    """取该设备首个集合的总线类型。"""
    for e in g.get("entries", []):
        if e.get("bus_type") is not None:
            return e["bus_type"]
    return None


def _log_path() -> str:
    """exe 同目录下的日志文件；源码运行时落在脚本目录。"""
    base = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) \
        else os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, "battery.log")


def _install_excepthook():
    """未捕获异常追加到日志，避免进程静默退出后无痕迹可查。"""
    import traceback

    def hook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        try:
            with open(_log_path(), "a", encoding="utf-8") as f:
                f.write("\n[未捕获异常]\n" + "".join(
                    traceback.format_exception(exc_type, exc, tb)) + "\n")
        except OSError:
            pass

    sys.excepthook = hook


# --------------------------------------------------------------------------- #
# 枚举与电量读取
# --------------------------------------------------------------------------- #
def enumerate_devices():
    """返回 { (vid, pid): {"info", "irrelevant", "proto", "proto_entry", "entries"} }。"""
    groups = {}
    for entry in hid.enumerate(0, 0):
        if is_virtual(entry):
            continue

        vid = entry.get("vendor_id") or 0
        pid = entry.get("product_id") or 0
        key = (vid, pid)
        group = groups.setdefault(
            key,
            {
                "info": KNOWN_DEVICES.get(key),
                "irrelevant": IRRELEVANT_VID_PID.get(key),
                "proto": None,
                "proto_entry": None,
                "entries": [],
            },
        )

        usage_page = entry.get("usage_page")
        usage = entry.get("usage")
        label, nature = classify_usage(usage_page, usage)
        group["entries"].append(
            {
                "interface": entry.get("interface_number"),
                "usage_page": usage_page,
                "usage": usage,
                "label": label,
                "nature": nature,
                "product_string": entry.get("product_string") or "",
                "manuf_string": entry.get("manufacturer_string") or "",
                "path": entry.get("path") or "",
                "bus_type": entry.get("bus_type"),
            }
        )

        proto = match_protocol(vid, pid, usage_page, usage)
        if proto:
            group["proto"] = proto
            group["proto_entry"] = group["entries"][-1]
    return groups


def _display_level(proto, raw: int) -> int:
    """按协议配置把原始字节归整为显示电量。range10：官方 10 档四舍五入到整十。"""
    if proto.get("display") == "range10":
        raw = max(0, min(100, raw))
        return (raw + 5) // 10 * 10
    return raw


def _read_feature(proto, entry):
    """feature report 通道：ctypes 直调 HidD_SetFeature / HidD_GetFeature。

    返回 (显示电量, 充电标志)，失败返回 None。充电标志 1=充电 / 0=放电 / None=未解析。
    """
    if _kernel32 is None or _hid_dll is None:
        return None
    path = entry["path"]
    if isinstance(path, bytes):
        path = path.decode(errors="replace")
    rlen = proto.get("feature_len", 65)
    invalid = ctypes.wintypes.HANDLE(-1).value
    h = _kernel32.CreateFileW(path, _GENERIC_RW, _FILE_SHARE_RW, None,
                              _OPEN_EXISTING, 0, None)
    if h == invalid:
        return None
    try:
        req = (ctypes.c_ubyte * rlen)()
        data = proto["request_data"]
        for i, b in enumerate(data[:rlen - 1]):
            req[i + 1] = b  # buf[0]=reportId(0)，buf[1..]=data
        if not _hid_dll.HidD_SetFeature(h, req, rlen):
            return None
        time.sleep(0.12)
        buf = (ctypes.c_ubyte * rlen)()
        if not _hid_dll.HidD_GetFeature(h, buf, rlen):
            return None
        payload = list(buf[1:rlen])
        hdr = proto["header"]
        if payload and payload[0] != hdr[0]:
            return None
        level = payload[proto["level_byte"]]
        if not (0 <= level <= 100):
            return None
        charging = None
        if proto.get("charge_byte") is not None:
            charging = 1 if payload[proto["charge_byte"]] else 0
        return _display_level(proto, level), charging
    except OSError:
        return None
    finally:
        try:
            _kernel32.CloseHandle(h)
        except OSError:
            pass


def read_battery(proto, entry):
    """按已打通协议读取电量；返回 (显示电量, 充电标志)，失败/休眠返回 None。

    充电标志：1=充电中，0=放电，None=协议不解析该位。
    mc_bits 协议：字节最高位=充电标志，低 7 位=电量百分比。
    """
    if proto.get("channel") == "feature":
        return _read_feature(proto, entry)
    dev = hid.device()
    try:
        dev.open_path(entry["path"])
        dev.set_nonblocking(True)
        for _ in range(READ_ATTEMPTS):
            written = dev.write(proto["request"])
            # 设备 output report 长度可能大于发送缓冲（hidapi 按报告长度补零），
            # 仅要求写入成功，不以返回字节数等于缓冲长度作为通过条件。
            if written <= 0:
                continue
            time.sleep(READ_GAP)
            for _ in range(READ_FRAMES):
                resp = dev.read(64)
                if not resp:
                    continue
                if (len(resp) > proto["level_byte"]
                        and resp[0] == proto["header"][0]
                        and resp[1] == proto["header"][1]):
                    raw = resp[proto["level_byte"]]
                    if proto.get("mc_bits"):
                        charging = (raw >> 7) & 1
                        cand = raw & 127
                    else:
                        charging = None
                        cand = raw
                    if 0 <= cand <= 100:
                        return _display_level(proto, cand), charging
        return None
    except (OSError, ValueError):
        return None
    finally:
        try:
            dev.close()
        except OSError:
            pass


def read_device(g: dict, vid: int, pid: int) -> dict:
    """返回结构化设备状态，供托盘菜单与桌面悬浮卡片共用。

    字段：name/bus/kind/key/level/charging/calibrated/status_text/online/irrelevant。
    level 为 None 表示当前读不到可信电量；status_text 是兜底展示文本。
    """
    title = _device_title(g, vid, pid)
    bus = _bus_label(_group_bus(g))
    kind = (g["info"] or {}).get("kind", "") if g["info"] else ""
    info = g["info"] or {}
    wired = bool(info.get("wired"))
    item = {
        "name": title, "bus": bus, "kind": kind, "key": f"{vid:04X}:{pid:04X}",
        "level": None, "charging": None, "calibrated": True, "wired": wired,
        "status_text": "", "online": True, "irrelevant": False,
    }
    if g["irrelevant"]:
        item["irrelevant"] = True
        item["name"] = f"{g['irrelevant']}（无关）"
        item["status_text"] = "无关设备，不读取电量"
        return item
    if info.get("no_battery"):
        # 仅有线、无电池设备：不读电量，固定显示在线与满格 100%。
        item["level"] = 100
        item["calibrated"] = True
        item["status_text"] = "有线 · 在线"
        return item
    if g["proto"] is None:
        item["status_text"] = "协议待逆向"
        item["calibrated"] = False
        return item
    res = read_battery(g["proto"], g["proto_entry"])
    if res is None:
        item["status_text"] = "读取失败 / 设备休眠"
        item["calibrated"] = g["proto"].get("calibrated", True)
        return item
    level, charging = res
    item["level"] = level
    item["charging"] = charging
    item["calibrated"] = g["proto"].get("calibrated", True)
    if charging == 1:
        item["status_text"] = "充电中"
    elif level == 100:
        item["status_text"] = "100%（已充满）"
    else:
        item["status_text"] = f"{level}%"
    if not item["calibrated"]:
        item["status_text"] += "（读数待校准）"
    return item


def _device_status(g) -> str:
    """单台设备在菜单/提示里的电量状态文本（兼容旧调用，走 read_device）。"""
    # 这里拿不到 vid/pid，仅用于日志菜单；直接复用 proto 路径生成文本。
    info = g["info"] or {}
    if info.get("no_battery"):
        return "有线 · 在线"
    if g["proto"] is not None:
        res = read_battery(g["proto"], g["proto_entry"])
        if res is None:
            return "读取失败 / 设备休眠"
        level, charging = res
        if charging == 1:
            text = "充电中"
        elif level == 100:
            text = "100%（已充满）"
        else:
            text = f"{level}%"
        if not g["proto"].get("calibrated", True):
            text += "（读数待校准）"
        return text
    return "协议待逆向"


def _device_title(g: dict, vid: int, pid: int) -> str:
    """设备显示名：用户别名 > 登记名 > HID 产品名兜底。"""
    key = f"{vid:04X}:{pid:04X}"
    alias = history.get_alias(key)
    if alias:
        return alias
    info = g["info"]
    if info:
        return info["name"]
    if g["entries"]:
        ps = g["entries"][0].get("product_string") or ""
        if ps:
            return ps
    return f"未知设备 {vid:04X}:{pid:04X}"


# --------------------------------------------------------------------------- #
# 统一状态色阶（托盘图标与桌面卡片共用）：
#   充电中 → 绿 + 闪电标记；电量 <10% → 红；<30% → 黄；其余放电 → 绿；读不到 → 灰。
# --------------------------------------------------------------------------- #
COLOR_CHARGING = (52, 199, 89, 255)    # #34C759 绿（充电）
COLOR_CRITICAL = (255, 59, 48, 255)    # #FF3B30 红
COLOR_LOW = (255, 159, 10, 255)        # #FF9F0A 黄/橙
COLOR_NORMAL = (52, 199, 89, 255)      # #34C759 绿（普通放电）
COLOR_UNKNOWN = (142, 142, 147, 255)   # #8E8E93 灰

STATE_COLORS = {
    "charging": COLOR_CHARGING,
    "critical": COLOR_CRITICAL,
    "low": COLOR_LOW,
    "normal": COLOR_NORMAL,
    "offline": COLOR_UNKNOWN,
}


def state_color(level, charging):
    """单台设备的状态色（卡片环/文字用）。"""
    if level is None:
        return COLOR_UNKNOWN
    if charging == 1:
        return COLOR_CHARGING
    if level < 10:
        return COLOR_CRITICAL
    if level < 30:
        return COLOR_LOW
    return COLOR_NORMAL


def summarize_state(items: list):
    """汇总在线设备得到托盘图标状态。

    返回 (state, lowest_level, color)；任一设备优先级：充电 > 红 > 黄 > 普通。
    """
    relevant = [i for i in items if not i.get("irrelevant")]
    if not relevant:
        return "offline", None, STATE_COLORS["offline"]
    levels = []
    if any(i.get("charging") == 1 for i in relevant):
        state = "charging"
    else:
        levels = [i["level"] for i in relevant if i["level"] is not None]
        if any(l < 10 for l in levels):
            state = "critical"
        elif any(l < 30 for l in levels):
            state = "low"
        else:
            state = "normal"
    lowest = min(levels) if levels else None
    return state, lowest, STATE_COLORS[state]


def build_report(groups: dict, hist: dict = None) -> str:
    lines = ["=== 外设电量 ==="]
    physical = 0
    for (vid, pid), g in sorted(groups.items()):
        if g["irrelevant"]:
            title = f"{g['irrelevant']}（无关）"
            lines.append("")
            lines.append(f"● {title}  [{vid:04X}:{pid:04X}]  无关设备，不读取电量")
            continue

        title = _device_title(g, vid, pid)
        physical += 1
        status = _device_status(g)
        bus = _bus_label(_group_bus(g))
        lines.append("")
        lines.append(f"● {title}  [{vid:04X}:{pid:04X}]  [{bus}]  电量：{status}")
        if g["proto"] is not None:
            lines.append(f"    协议：{g['proto']['label']}")
        else:
            for e in g["entries"]:
                tag = "私有候选" if e["nature"] == "vendor" else "标准"
                lines.append(f"    - MI_{e['interface']} | {tag} | {e['label']}")

    lines.insert(1, f"当前在线（不含无关/虚拟）：{physical} 台")

    # 历史离线设备段：台账里见过、本次未接入的外设
    if hist:
        offline = history.offline_devices(hist)
        if offline:
            lines.append("")
            lines.append(f"--- 历史设备（当前离线，{len(offline)} 台）---")
            for key, rec in sorted(
                offline.items(),
                key=lambda kv: kv[1].get("last_seen") or "",
                reverse=True,
            ):
                name = rec.get("product") or key
                last = rec.get("last_seen") or "—"
                lines.append(f"● {name}  [{key}]  离线，最近连接：{last}")

    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# 托盘界面
# --------------------------------------------------------------------------- #
def make_icon_image(state: str = "offline", level=None, count=None):
    """竖向电池托盘图标。

    外框线条与内部填充同为状态色，框与色块之间留一圈细白缝分层；
    充电态在电池中央叠加白色闪电。
    """
    from PIL import Image, ImageDraw

    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    white = (255, 255, 255, 255)
    color = STATE_COLORS.get(state, COLOR_UNKNOWN)

    body = (15, 11, 47, 55)      # 电池主体（竖向）
    cap = (26, 5, 36, 11)        # 顶部电极
    gap = (19, 15, 43, 51)       # 框与色块之间的白缝
    inner = (21, 17, 41, 49)      # 内部电量填充区

    # 外框：状态色粗线；电极同色
    d.rounded_rectangle(cap, radius=2, fill=color)
    d.rounded_rectangle(body, radius=6, outline=color, width=4)
    # 细白缝，把彩色外框与内部色块分开
    d.rounded_rectangle(gap, radius=4, outline=white, width=2)

    if level is not None and state != "offline":
        ratio = max(0, min(100, level)) / 100
        h = (inner[3] - inner[1]) * ratio
        d.rounded_rectangle(
            (inner[0], inner[3] - h, inner[2], inner[3]),
            radius=2, fill=color,
        )
    else:
        # 读不到电量：空心电池，中间画一个小灰横条表示未知
        d.rectangle((27, 30, 37, 33), fill=COLOR_UNKNOWN)

    # 充电中：电池中央叠一个白色闪电
    if state == "charging":
        bolt = [(31, 20), (26, 33), (30, 33), (27, 45), (36, 31), (32, 31)]
        d.polygon(bolt, fill=white)
    return img


# --------------------------------------------------------------------------- #
# 托盘轮换图标：单台设备的类型剪影 + 百分比数字（多台在线时左键点图标手动切换）
# --------------------------------------------------------------------------- #
def _kind_of(kind: str) -> str:
    k = (kind or "").lower()
    if "鼠" in k or k == "mouse":
        return "mouse"
    if "键" in k or k == "keyboard":
        return "keyboard"
    if "耳机" in k or "耳麦" in k or "headset" in k or "headphone" in k:
        return "headset"
    if "手柄" in k or "gamepad" in k or "controller" in k:
        return "gamepad"
    return "device"


_TRAY_FONT_CACHE = {}


def _tray_font(size: int):
    if size not in _TRAY_FONT_CACHE:
        from PIL import ImageFont
        for path in (r"C:\Windows\Fonts\segoeuib.ttf",
                     r"C:\Windows\Fonts\msyhbd.ttc",
                     r"C:\Windows\Fonts\arialbd.ttf"):
            try:
                _TRAY_FONT_CACHE[size] = ImageFont.truetype(path, size)
                break
            except OSError:
                continue
        else:
            _TRAY_FONT_CACHE[size] = ImageFont.load_default()
    return _TRAY_FONT_CACHE[size]


def _draw_shape_icon(d, kind: str, size: int, color, text: str, font):
    """按设备类型画轮廓形状，数字置于形状内/上方。

    keyboard 方形 / mouse 圆形 / headset 半圆 / gamepad 底部横线；其余用方形兜底。
    """
    w = max(3, size // 9)
    sw = 1
    bb = d.textbbox((0, 0), text, font=font, stroke_width=sw)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    tx = (size - tw) / 2 - bb[0]
    ty = (size - th) / 2 - bb[1]

    if kind == "keyboard":
        box = (size * 0.03, size * 0.07, size * 0.97, size * 0.93)
        d.rounded_rectangle(box, radius=size * 0.1, outline=color, width=w)
        d.text((tx, ty), text, font=font, fill=color, stroke_width=sw, stroke_fill=color)
    elif kind == "mouse":
        box = (size * 0.03, size * 0.03, size * 0.97, size * 0.97)
        d.ellipse(box, outline=color, width=w)
        d.text((tx, ty), text, font=font, fill=color, stroke_width=sw, stroke_fill=color)
    elif kind == "headset":
        box = (size * 0.07, size * 0.1, size * 0.93, size * 0.9)
        d.arc(box, 180, 360, fill=color, width=w)
        ew = size * 0.11
        d.rounded_rectangle((box[0] - ew * 0.2, box[3] - size * 0.18,
                             box[0] + ew, box[3]), radius=2, fill=color)
        d.rounded_rectangle((box[2] - ew, box[3] - size * 0.18,
                             box[2] + ew * 0.2, box[3]), radius=2, fill=color)
        d.text((tx, ty + size * 0.05), text, font=font, fill=color, stroke_width=sw, stroke_fill=color)
    elif kind == "gamepad":
        d.line((size * 0.08, size * 0.87, size * 0.92, size * 0.87),
               fill=color, width=w)
        d.text((tx, ty - size * 0.1), text, font=font, fill=color, stroke_width=sw, stroke_fill=color)
    else:
        box = (size * 0.03, size * 0.07, size * 0.97, size * 0.93)
        d.rounded_rectangle(box, radius=size * 0.08, outline=color, width=w)
        d.text((tx, ty), text, font=font, fill=color, stroke_width=sw, stroke_fill=color)


def make_cycle_icon_image(item):
    """单台设备托盘图标：类型形状轮廓 + 形状内百分比；item 为 None 表示无在线设备。"""
    from PIL import Image, ImageDraw

    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    if item is None:
        color = COLOR_UNKNOWN
        kind = "device"
        level, charging = None, None
    else:
        level = item.get("level")
        charging = item.get("charging")
        color = state_color(level, charging)
        kind = _kind_of(item.get("kind", ""))

    text = "—" if level is None else f"{level}"
    font = _tray_font(38)
    _draw_shape_icon(d, kind, size, color, text, font)

    # 充电闪电（形状右上角）
    if charging == 1:
        bolt = [(56, 4), (50, 18), (54, 18), (51, 30), (61, 15), (56, 15)]
        d.polygon(bolt, fill=(255, 255, 255, 255))
    return img


class TrayApp:
    def __init__(self):
        self.groups = {}
        self.hist = {"devices": {}}
        self.report = ""
        self.icon = None
        self.card = None
        self.app = None
        self.cycle_index = 0

    def refresh(self):
        self.groups = enumerate_devices()
        self.hist = history.update_history(self.groups)
        self.report = build_report(self.groups, self.hist)
        # 统一读一遍结构化结果，供托盘菜单、tooltip 与图标状态共用。
        self.online_items = []
        for (vid, pid), g in sorted(self.groups.items()):
            if g["irrelevant"]:
                continue
            self.online_items.append(read_device(g, vid, pid))

        try:
            # 中枢只留一条 report（最后写入者覆盖），所以主实例要定期复报一次：
            # 否则第二实例上报的 already_running 会一直挂在那里。
            import hub
            n = len([x for x in self.online_items if not x.get("irrelevant")])
            hub.report("ready" if n else "degraded", primary=True, online=n)
        except Exception:
            pass

        if self.icon is not None:
            self._render_tray()
            self.icon.menu = self._build_menu()
        try:
            # 追加写：以前用 "w" 会把 [中枢]/[退出] 这些事件行冲掉，排查时看不见现场。
            # 超过 512 KB 轮转一次，避免无限增长。
            path = _log_path()
            if os.path.exists(path) and os.path.getsize(path) > 512 * 1024:
                os.replace(path, path + ".1")
            stamp = time.strftime("%Y-%m-%d %H:%M:%S")
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"\n===== {stamp} =====\n" + self.report + "\n")
        except OSError:
            pass
        print(self.report)

    def _online_battery_items(self):
        return [x for x in self.online_items if not x.get("irrelevant")]

    def _render_tray(self):
        """按当前轮换索引渲染托盘图标与提示；无在线设备时显示灰色兜底。"""
        if self.icon is None:
            return
        items = self._online_battery_items()
        if not items:
            self.icon.icon = make_cycle_icon_image(None)
            self.icon.title = "外设电量（无在线设备）"
            return
        if self.cycle_index >= len(items):
            self.cycle_index = 0
        it = items[self.cycle_index]
        self.icon.icon = make_cycle_icon_image(it)
        total = len(items)
        suffix = f"（{self.cycle_index + 1}/{total}）" if total > 1 else ""
        self.icon.title = f"{it['name']}：{it['status_text']}{suffix}"[:127]

    def flash_tray(self, times: int = 3, interval: float = 0.22):
        """托盘图标闪几下，代表"我已经在跑了"，不弹卡片。

        第二实例/中枢激活时用这个代替弹窗，避免误触时突然跳出一张卡片。
        可在配置里把 card_on_activate 设为 true 换回弹卡片的行为。
        """
        def _run():
            if self.icon is None:
                return
            from PIL import Image
            try:
                base = self.icon.icon
                if base is None:
                    return
                base = base.convert("RGBA")
                ghost = base.copy()
                ghost.putalpha(110)                      # 半透明 = "闪一下"的暗态
                for _ in range(times):
                    self.icon.icon = ghost
                    time.sleep(interval)
                    self.icon.icon = base
                    time.sleep(interval)
            except Exception:
                pass

        threading.Thread(target=_run, daemon=True).start()

    def _on_tray_activate(self, *_args):
        """左键单击托盘图标：重读一次电量，并切换到下一台在线设备（手动轮换，不再自动跳）。"""
        import traceback
        try:
            self.refresh()
            items = self._online_battery_items()
            if len(items) > 1:
                self.cycle_index = (self.cycle_index + 1) % len(items)
            self._render_tray()
        except Exception:
            try:
                with open(_log_path(), "a", encoding="utf-8") as f:
                    f.write("\n[点击切换异常]\n" + traceback.format_exc() + "\n")
            except OSError:
                pass

    def _build_menu(self):
        import pystray

        offline = []
        for key, rec in sorted(
            history.offline_devices(self.hist).items(),
            key=lambda kv: kv[1].get("last_seen") or "",
            reverse=True,
        ):
            name = rec.get("product") or key
            last = rec.get("last_seen") or "—"
            offline.append((name, f"离线，最近连接：{last}", key))

        items = []
        items.append(pystray.MenuItem("切换下一台并刷新（左键点图标）",
                                      self._on_tray_activate, default=True))
        for it in self.online_items:
            items.append(pystray.MenuItem(f"{it['name']}：{it['status_text']}", None, enabled=False))
        if self.online_items and offline:
            items.append(pystray.Menu.SEPARATOR)
        for name, status, key in offline:
            items.append(pystray.MenuItem(f"{name}：{status}", None, enabled=False))
        if items:
            items.append(pystray.Menu.SEPARATOR)
        items.append(pystray.MenuItem("显示/隐藏电量卡片", self.toggle_card,
                                       checked=self._card_visible))
        items.append(pystray.MenuItem("刷新", self.refresh))
        theme_menu = pystray.Menu(
            pystray.MenuItem("浅色", lambda: self._set_theme("light"),
                             checked=lambda i: history.get_config().get("theme") == "light"),
            pystray.MenuItem("深色", lambda: self._set_theme("dark"),
                             checked=lambda i: history.get_config().get("theme") == "dark"),
            pystray.MenuItem("随系统", lambda: self._set_theme("system"),
                             checked=lambda i: history.get_config().get("theme") == "system"),
        )
        items.append(pystray.MenuItem("主题", theme_menu))
        items.append(pystray.MenuItem("刷新间隔…", self._set_interval))
        items.append(pystray.MenuItem("查看日志明细", self.show_detail))
        items.append(pystray.MenuItem("退出", self.on_quit))
        return pystray.Menu(*items)

    def _set_theme(self, theme: str):
        """切换卡片主题并持久化。"""
        history.set_config(theme=theme)
        if self.card is not None:
            self.card.apply_theme(theme)

    def _set_interval(self):
        """设置自动刷新周期：先选单位（秒/分/时），再填数值，改后立即生效。"""
        from PySide6.QtWidgets import QInputDialog
        units = ["秒", "分", "时"]
        unit, ok = QInputDialog.getItem(None, "刷新间隔", "选择单位：", units, 0, False)
        if not ok:
            return
        val, ok = QInputDialog.getDouble(None, "刷新间隔", "间隔数值：", 30, 1, 9999, 0)
        if not ok:
            return
        factor = {"秒": 1, "分": 60, "时": 3600}[unit]
        seconds = max(1, int(round(val * factor)))
        history.set_config(refresh_seconds=seconds)
        if self.card is not None:
            self.card.set_refresh_interval(seconds)

    def _card_visible(self, _item=None) -> bool:
        return self.card is not None and self.card.isVisible()

    def toggle_card(self, *_):
        if self.card is None:
            return
        if self.card.isVisible():
            self.card.mark_hidden()
            self.card.hide()
        else:
            self.card.mark_shown()
            self.card.show()

    def show_detail(self, *_):
        # 用系统记事本打开日志；标准窗口，右上角 X 即可关闭
        try:
            os.startfile(_log_path())
        except OSError:
            pass

    def on_quit(self, *_):
        """退出入口。可能来自 pystray 菜单回调线程，也可能来自 Qt 主线程。

        注意：pystray 的菜单回调本身跑在图标的消息循环里，若在这里直接
        icon.stop()，它会等自己所在的消息循环结束 → 自锁卡死。所以先立刻
        返回，把真正的退出流程丢到独立线程里做。
        """
        if getattr(self, "_quitting", False):
            return
        self._quitting = True
        threading.Thread(target=self._quit_worker, daemon=True).start()

    def _quit_worker(self):
        """真正执行退出：停刷新线程 → 停托盘 → 退 Qt → 兜底硬退。"""
        import traceback

        # 兜底看门狗：任一步卡住，3 秒后直接结束进程，绝不留在"正在退出"状态
        watchdog = threading.Timer(3.0, lambda: os._exit(0))
        watchdog.daemon = True
        watchdog.start()

        def _log(msg):
            try:
                with open(_log_path(), "a", encoding="utf-8") as f:
                    f.write(f"[退出] {msg}\n")
            except OSError:
                pass

        # 0) 先告诉中枢"我要走了"，让卡片回到「未运行」；中枢没起就静默跳过
        try:
            import hub
            hub.report("stopped", primary=True, blocking=True, timeout=0.6)
            _log("已上报 stopped")
        except Exception:
            pass

        # 1) 先等卡片的 Qt 后台线程收尾，否则 QThread 还在跑时退 Qt 会卡住
        try:
            if self.card is not None:
                self.card.stop_worker()
            _log("刷新线程已停止")
        except Exception:
            _log("停刷新线程异常\n" + traceback.format_exc())

        # 2) 停托盘（必须在别的线程调用，消息循环才能处理 WM_STOP 退出）
        try:
            if self.icon is not None:
                self.icon.stop()
            _log("托盘已停止")
        except Exception:
            _log("停托盘异常\n" + traceback.format_exc())

        # 3) 退 Qt 事件循环：跨线程用队列调用，避免直接调 app.quit()
        try:
            app = self.app
            if app is not None:
                from PySide6.QtCore import QMetaObject, Qt as _Qt
                QMetaObject.invokeMethod(app, "quit", _Qt.QueuedConnection)
            _log("已请求 Qt 退出")
        except Exception:
            _log("退 Qt 异常\n" + traceback.format_exc())

        # 4) 正常情况主线程会先结束进程；走到这里说明还有残留，硬退
        time.sleep(1.5)
        _log("强制结束进程")
        os._exit(0)

    def _auto_refresh_loop(self):
        import traceback
        while True:
            cfg = history.get_config()
            interval = max(1, int(cfg.get("refresh_seconds", REFRESH_INTERVAL)))
            time.sleep(interval)
            try:
                self.refresh()
            except Exception:
                # 线程内异常不能静默吞掉：追加到日志，便于事后排查；下一轮继续刷新。
                try:
                    with open(_log_path(), "a", encoding="utf-8") as f:
                        f.write("\n[刷新异常]\n" + traceback.format_exc() + "\n")
                except OSError:
                    pass

    def start_tray(self):
        """创建托盘图标并在后台线程跑 pystray 消息循环（由 main 在 QApplication 内调用）。"""
        import pystray

        self.refresh()
        self.icon = pystray.Icon("device-battery", make_cycle_icon_image(None),
                                 "外设电量（读取中…）", self._build_menu())
        # 就绪状态由 refresh() 统一上报，这里不再重复发
        threading.Thread(target=self._auto_refresh_loop, daemon=True).start()
        self.icon.run()


def _bootstrap_qt_path():
    """PySide6 装在短目录以避开 Windows 长路径限制；打包后随 exe 放 _libs 子目录。"""
    candidates = []
    if getattr(sys, "frozen", False):
        candidates.append(os.path.join(os.path.dirname(sys.executable), "_libs"))
    candidates.append(r"C:\pylibs")
    for c in candidates:
        if c and os.path.isdir(c) and c not in sys.path:
            sys.path.insert(0, c)


def main():
    parser = argparse.ArgumentParser(description="外设电量托盘工具")
    parser.add_argument("--dump", action="store_true", help="只打印枚举与电量结果，不起托盘")
    args = parser.parse_args()

    if args.dump:
        groups = enumerate_devices()
        hist = history.update_history(groups)
        print(build_report(groups, hist))
        return

    # 单实例：不管从中枢、桌面快捷方式、开机自启还是命令行启动，只留一个进程。
    # 抢不到互斥体说明已有实例：报一声、让主实例的托盘闪一下，然后自己退出。
    import hub

    if not hub.acquire_primary():
        # 顺序很重要：先把自己的 already_running 报上去，再通知主实例。
        # 反过来的话，主实例收到通知会立即复报 ready，然后被本进程的 already_running 覆盖。
        hub.report("already_running", primary=False, blocking=True)
        hub.signal_existing()
        print("外设电量托盘已在运行（托盘图标会闪一下作提示）。")
        return

    _bootstrap_qt_path()
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QMetaObject, Qt as _Qt
    import pystray
    from widget import BatteryCard

    app = QApplication(sys.argv)
    # 卡片是唯一的 Qt 顶层窗口（托盘为 pystray 原生图标）；隐藏/关闭卡片时
    # 不连带退出进程，托盘常驻，避免“隐藏卡片后整个程序消失”。
    app.setQuitOnLastWindowClosed(False)
    _install_excepthook()
    tray = TrayApp()
    tray.app = app
    card = BatteryCard()
    tray.card = card
    card.quit_requested.connect(tray.on_quit)

    # 中枢侧「激活」/ 第二实例唤起的处理。
    # 默认什么都不显示：不弹卡片、也不闪图标（闪动容易让人以为程序在反复重启）。
    # 想要提示，配置里二选一：
    #   flash_on_activate: true  → 托盘图标闪三下
    #   card_on_activate:  true  → 弹出电量卡片
    def _on_hub_activate():
        cfg = {}
        try:
            cfg = history.get_config()
        except Exception:
            cfg = {}

        action = "无提示"
        try:
            if cfg.get("card_on_activate"):
                QMetaObject.invokeMethod(card, "activate_from_hub", _Qt.QueuedConnection)
                action = "弹卡片"
            elif cfg.get("flash_on_activate"):
                tray.flash_tray()
                action = "闪托盘图标"
        except Exception:
            pass

        try:
            with open(_log_path(), "a", encoding="utf-8") as f:
                f.write(f"[激活] {action}\n")
        except OSError:
            pass

        # 被唤起说明"其实我在跑"，顺手复报一次，覆盖第二实例的 already_running
        try:
            n = len([x for x in getattr(tray, "online_items", []) if not x.get("irrelevant")])
            hub.report("ready" if n else "degraded", primary=True, online=n)
        except Exception:
            pass

    hub.watch_activate(_on_hub_activate)

    threading.Thread(target=tray.start_tray, daemon=True).start()
    card.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()


