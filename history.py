# -*- coding: utf-8 -*-
"""外设历史台账持久化。

每次刷新把当前在线的 HID 设备合并进本地 JSON 台账；本次不在线的历史设备
标记为离线并保留最近连接时间。托盘列表因此既能看到当前在线设备，也能看到
历史连接过、当前未接入的设备。

台账文件与可执行文件 / 脚本同目录：device_history.json。
"""

import json
import os
import sys
from datetime import datetime


def _history_path() -> str:
    """台账文件路径；frozen（exe）落在 exe 同目录，源码运行落在脚本目录。"""
    base = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) \
        else os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, "device_history.json")


def load_history() -> dict:
    """读取台账；文件缺失 / 损坏时返回空结构。"""
    path = _history_path()
    if not os.path.exists(path):
        return {"devices": {}}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("devices"), dict):
            return data
    except (OSError, ValueError):
        pass
    return {"devices": {}}


def save_history(hist: dict) -> None:
    path = _history_path()
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(hist, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


def _collections_summary(entries: list) -> list:
    """保留集合摘要，便于台账回看私有候选通道。"""
    out = []
    for e in entries:
        out.append({
            "mi": e.get("interface"),
            "usage_page": e.get("usage_page"),
            "usage": e.get("usage"),
            "label": e.get("label"),
            "nature": e.get("nature"),
            "bus_type": e.get("bus_type"),
        })
    return out


def update_history(groups: dict) -> dict:
    """把本次枚举结果合并进台账，返回最新台账。

    groups 结构同 monitor.enumerate_devices：
    {(vid, pid): {"info", "irrelevant", "proto", "entries": [...]}}
    """
    hist = load_history()
    devs = hist.setdefault("devices", {})
    now = datetime.now().isoformat(timespec="seconds")
    online_keys = set()

    for (vid, pid), g in groups.items():
        if g.get("irrelevant"):
            continue
        key = f"{vid:04X}:{pid:04X}"
        online_keys.add(key)
        entries = g.get("entries", [])
        product = ""
        manuf = ""
        if entries:
            product = entries[0].get("product_string") or ""
            manuf = entries[0].get("manuf_string") or ""
        info = g.get("info")
        if not product and info:
            product = info.get("name", "")

        rec = devs.setdefault(key, {"vid": vid, "pid": pid, "first_seen": now})
        rec["vid"] = vid
        rec["pid"] = pid
        if product:
            rec["product"] = product
        if manuf:
            rec["manuf"] = manuf
        rec["kind_hint"] = (info or {}).get("kind", "") if info else ""
        bus = next((e.get("bus_type") for e in entries if e.get("bus_type") is not None), None)
        if bus is not None:
            rec["bus_type"] = bus
        rec["last_seen"] = now
        rec["online"] = True
        rec["collections"] = _collections_summary(entries)

    # 本次未出现的历史设备标记离线，保留最近连接时间
    for key, rec in devs.items():
        if key not in online_keys:
            rec["online"] = False

    save_history(hist)
    return hist


def online_devices(hist: dict) -> dict:
    return {k: v for k, v in hist.get("devices", {}).items() if v.get("online")}


def offline_devices(hist: dict) -> dict:
    return {k: v for k, v in hist.get("devices", {}).items() if not v.get("online")}


# --------------------------------------------------------------------------- #
# 设备别名：用户在卡片上点击名称自定义的显示名，按 VID:PID 持久化。
# --------------------------------------------------------------------------- #
def get_alias(key: str) -> str:
    """返回设备别名；未设置返回空串。"""
    hist = load_history()
    return hist.get("aliases", {}).get(key, "") or ""


def set_alias(key: str, name: str) -> None:
    """设置别名；name 为空串时清除该别名。"""
    hist = load_history()
    aliases = hist.setdefault("aliases", {})
    name = (name or "").strip()
    if name:
        aliases[key] = name
    else:
        aliases.pop(key, None)
    save_history(hist)


# --------------------------------------------------------------------------- #
# 全局配置：主题（light/dark/system）、刷新间隔（秒）。
# --------------------------------------------------------------------------- #
DEFAULT_CONFIG = {
    "theme": "system",        # light / dark / system
    "refresh_seconds": 30,    # 自动刷新周期（秒）
}


def get_config() -> dict:
    """读取全局配置，缺省项用默认值补齐。"""
    hist = load_history()
    cfg = dict(DEFAULT_CONFIG)
    cfg.update(hist.get("config", {}) or {})
    return cfg


def set_config(**kwargs) -> None:
    """更新全局配置并持久化。"""
    hist = load_history()
    cfg = hist.setdefault("config", {})
    cfg.update(kwargs)
    save_history(hist)
