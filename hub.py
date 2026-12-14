# -*- coding: utf-8 -*-
"""应用中枢（本地 Hub）对接：单实例 + 激活通道 + 状态自报。

对应规范：《AI服务中枢 / 08_应用接入规范》
  - 第二节 单实例契约：命名互斥体 Mutex 判唯一 → 第二实例激活主实例 → 退出
  - 第一节 自报契约：应用主动 POST 到中枢，中枢不需要来拉（本工具没有端口）
  - 2.3 方式 B：主实例建命名事件，等激活信号自己弹卡片（比 FindWindow 抢前台稳）

所有网络操作都是 best-effort：中枢没起、端点还没实现（规范 §三 仍是规划项）、
超时，一律静默失败，绝不影响托盘本身的启动与退出。
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
import threading
import time
import urllib.request

APP_ID = "device-battery-tray"
APP_NAME = "外设电量托盘"
VERSION = "1.1.0"

# 中枢地址可用环境变量覆盖，方便改端口/调试
HUB_BASE = os.environ.get("DEVHUB_BASE", "http://127.0.0.1:8766").rstrip("/")

# 中枢的登记 id 是它自己生成的（如 devicebatterytray），不一定等于我们的 APP_ID；
# 但 URL 路径用的是这个 id，所以启动时得先把它解析出来，否则上报一律 404。
APPS_JSON_CANDIDATES = [
    os.environ.get("DEVHUB_APPS_JSON"),
    r"E:\Dev\ServerManager\apps.json",
]

ERROR_ALREADY_EXISTS = 183
EVENT_MODIFY_STATE = 0x0002
INFINITE = 0xFFFFFFFF

_mutex_handle = None
_event_handle = None
_ns_used = None
_sid = None


# ----------------------------------------------------------------- 日志
def _log(msg: str) -> None:
    """写到和托盘同一个 battery.log，不要另建日志文件。"""
    try:
        base = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) \
            else os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(base, "battery.log"), "a", encoding="utf-8") as f:
            f.write(f"[中枢] {msg}\n")
    except OSError:
        pass


# ----------------------------------------------------------------- Win32
def _k32():
    k = ctypes.windll.kernel32
    k.CreateMutexW.restype = ctypes.c_void_p
    k.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    k.CreateEventW.restype = ctypes.c_void_p
    k.CreateEventW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_wchar_p]
    k.OpenEventW.restype = ctypes.c_void_p
    k.OpenEventW.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
    k.SetEvent.argtypes = [ctypes.c_void_p]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    k.WaitForSingleObject.restype = ctypes.c_uint32
    return k


def _create_object(factory, suffix: str):
    """优先 Global\\ 命名空间（跨会话）；普通用户没权限时退回 Local\\。"""
    k32 = _k32()
    for ns in ("Global", "Local"):
        name = f"{ns}\\{APP_ID}-{suffix}"
        k32.SetLastError(0)
        handle = factory(k32, name)
        if handle:
            return handle, name
    return None, None


def _exe_name() -> str:
    """本程序的 exe 文件名，用来在中枢的登记表里认自己。"""
    if getattr(sys, "frozen", False):
        return os.path.basename(sys.executable)
    return "DeviceBatteryTray.exe"


def resolve_sid() -> str:
    """解析中枢侧登记 id（URL 路径里的 {sid}）。

    优先级：环境变量 DEVHUB_SID → 读中枢的 apps.json 按 entry 文件名匹配 →
    退回 APP_ID（会对不上，只在没登记时用于观察日志）。
    """
    global _sid
    if _sid:
        return _sid

    env_sid = os.environ.get("DEVHUB_SID")
    if env_sid:
        _sid = env_sid
        return _sid

    target = _exe_name().lower()
    for path in APPS_JSON_CANDIDATES:
        if not path or not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                apps = json.load(f)
        except Exception:
            continue
        for item in apps if isinstance(apps, list) else []:
            entry = str(item.get("entry") or "")
            if os.path.basename(entry.replace("\\", "/")).lower() == target:
                _sid = str(item.get("id") or APP_ID)
                if _sid != APP_ID:
                    _log(f"登记 id = {_sid}（来自 {os.path.basename(path)}）")
                return _sid

    _sid = APP_ID
    return _sid


# ------------------------------------------------------------- 单实例契约
def acquire_primary() -> bool:
    """抢命名互斥体。

    True  = 本进程是主实例（句柄故意不关，进程结束由内核释放，天然免僵尸）
    False = 已有实例在跑
    """
    global _mutex_handle, _ns_used
    _mutex_handle, _ns_used = _create_object(
        lambda k, name: k.CreateMutexW(None, 1, name), "single")
    if _mutex_handle is None:
        # 拿不到互斥体时按"主实例"放行，宁可多开一个也不能让用户点不开
        _log("互斥体创建失败，按主实例继续")
        return True
    return _k32().GetLastError() != ERROR_ALREADY_EXISTS


def signal_existing() -> bool:
    """第二实例：给主实例的激活事件发一次信号。"""
    global _ns_used
    k32 = _k32()
    names = []
    if _ns_used:
        names.append(_ns_used.replace("-single", "-activate"))
    names += [f"Global\\{APP_ID}-activate", f"Local\\{APP_ID}-activate"]
    for name in names:
        h = k32.OpenEventW(EVENT_MODIFY_STATE, 0, name)
        if h:
            ok = bool(k32.SetEvent(h))
            k32.CloseHandle(h)
            return ok
    return False


def watch_activate(callback) -> bool:
    """主实例：后台线程等激活事件，收到就回调（回调里请自行切回 Qt 主线程）。"""
    global _event_handle
    _event_handle, _ = _create_object(
        lambda k, name: k.CreateEventW(None, 0, 0, name), "activate")
    if _event_handle is None:
        _log("激活事件创建失败，二次启动将不会弹卡片")
        return False

    k32 = _k32()

    def loop():
        while True:
            if k32.WaitForSingleObject(_event_handle, INFINITE) == 0:
                _log("收到激活信号")
                try:
                    callback()
                except Exception:
                    pass

    threading.Thread(target=loop, daemon=True).start()
    return True


# --------------------------------------------------------------- 自报契约
def _payload(state: str, primary: bool, extra: dict) -> dict:
    data = {
        "app": APP_ID,
        "name": APP_NAME,
        "version": VERSION,
        "pid": os.getpid(),
        "state": state,
        "primary": primary,
        "capabilities": ["battery-monitor", "hid-protocols", "tray-card"],
        # 本工具没有端口，控制面只能靠托盘菜单与命名事件，如实声明
        "control": {"shutdown": "tray-menu", "activate": f"event:{APP_ID}-activate"},
    }
    data.update(extra or {})
    return data


def report(state: str, primary: bool = True, blocking: bool = False,
           timeout: float = 1.5, **extra) -> None:
    """上报运行时状态。state: ready / loading / busy / degraded / error /
    already_running / stopped。失败静默。"""
    url = f"{HUB_BASE}/api/apps/{resolve_sid()}/report"
    body = json.dumps(_payload(state, primary, extra)).encode("utf-8")

    def _post():
        req = urllib.request.Request(
            url, data=body, method="POST",
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                code = resp.status
        except Exception as e:  # 中枢没起 / 端点未实现 / 超时，都只记一笔
            code = getattr(e, "code", None) or type(e).__name__
        _log(f"report {state} → {code}")

    if blocking:
        _post()          # 退出前用，确保发出去了再让进程消失
        return
    threading.Thread(target=_post, daemon=True).start()


def hub_available(timeout: float = 0.4) -> bool:
    """探一下中枢在不在，仅用于日志与调试，不参与控制流。"""
    try:
        with urllib.request.urlopen(f"{HUB_BASE}/", timeout=timeout) as resp:
            return resp.status < 500
    except Exception:
        return False