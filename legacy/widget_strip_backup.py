# -*- coding: utf-8 -*-
"""桌面常显电量横条卡片（PySide6）。

形态：贴任务栏托盘区左侧的一条圆角横条，每个在线设备一个「线性描边图标 + 电量百分比」。
电量可读 → 绿色；休眠 / 读取失败 → 灰色。

刷新：不做自动定时轮询；点击横条才读取一次最新电量（后台托盘同理，仅手动刷新）。
无边框、不进任务栏按钮、可拖动；托盘菜单可显隐；右键菜单可刷新 / 隐藏 / 退出。
"""
import ctypes
import ctypes.wintypes
import traceback

from PySide6.QtCore import Qt, QThread, Signal, QPoint, QPointF, QTimer, QRectF
from PySide6.QtGui import QColor, QPainter, QPen, QMouseEvent, QFont, QPainterPath
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QMenu, QApplication,
)

import monitor
import history


def _diag(msg: str):
    """保活诊断：写入同目录 battery.log，便于真机定位 Win+D 后卡片状态。"""
    try:
        with open(monitor._log_path(), "a", encoding="utf-8") as f:
            f.write(f"[卡片保活] {msg}\n")
    except OSError:
        pass


FONT_FAMILY = "Microsoft YaHei UI"
TEXT_POINT = 12
ICON_SIZE = 18
STRIP_H = 44

THEMES = {
    "light": {
        "bg": "#F9F9FB",
        "ink": "#1D1D1F",
        "subink": "#6E6E73",
        "offink": "#AEB0B5",
        "ring": "#248A3D",
    },
    "dark": {
        "bg": "#1C1C1E",
        "ink": "#F2F2F7",
        "subink": "#98989F",
        "offink": "#6E6E73",
        "ring": "#30D158",
    },
}

WM_MINIMIZE = 0x0006
WM_SYSCOMMAND = 0x0112
SC_MINIMIZE = 0xF020
WM_SHOWWINDOW = 0x0018


def _taskbar_geometry():
    """返回 (tray_top, tray_bottom, notify_left)；读不到兜底为主屏底部。"""
    try:
        u = ctypes.windll.user32
        tray = u.FindWindowW("Shell_TrayWnd", None)
        if tray:
            tr = ctypes.wintypes.RECT()
            u.GetWindowRect(tray, ctypes.byref(tr))
            notify_left = tr.left

            @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
            def _cb(h, _):
                nonlocal notify_left
                buf = ctypes.create_unicode_buffer(64)
                u.GetClassNameW(h, buf, 64)
                if buf.value == "TrayNotifyWnd":
                    nr = ctypes.wintypes.RECT()
                    u.GetWindowRect(h, ctypes.byref(nr))
                    notify_left = nr.left
                return True
            u.EnumChildWindows(tray, _cb, 0)
            return tr.top, tr.bottom, notify_left
    except Exception:
        pass
    screen = QApplication.primaryScreen().availableGeometry()
    return screen.bottom() - 48, screen.bottom(), screen.right() - 200


def _std_font(point: int = TEXT_POINT, bold: bool = False) -> QFont:
    f = QFont(FONT_FAMILY, point)
    f.setBold(bold)
    return f


def _system_is_dark() -> bool:
    """读取 Windows 个性化主题；读不到默认浅色。"""
    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
        return value == 0
    except Exception:
        return False


def resolve_theme(pref: str) -> str:
    if pref == "light":
        return "light"
    if pref == "dark":
        return "dark"
    return "dark" if _system_is_dark() else "light"


class _RefreshWorker(QThread):
    """后台枚举设备并读取电量，结果通过信号回主线程渲染。"""

    done = Signal(list, list)  # online items, offline items

    def run(self):
        online, offline = [], []
        try:
            groups = monitor.enumerate_devices()
            history.update_history(groups)
            for (vid, pid), g in sorted(groups.items()):
                online.append(monitor.read_device(g, vid, pid))
            online = [x for x in online if not x["irrelevant"]]
            for key, rec in sorted(
                history.offline_devices(history.load_history()).items(),
                key=lambda kv: kv[1].get("last_seen") or "",
                reverse=True,
            ):
                offline.append({
                    "name": rec.get("product") or key,
                    "key": key,
                    "last_seen": rec.get("last_seen") or "—",
                })
        except Exception:
            try:
                with open(monitor._log_path(), "a", encoding="utf-8") as f:
                    f.write("\n[卡片刷新异常]\n" + traceback.format_exc() + "\n")
            except OSError:
                pass
        self.done.emit(online, offline)


def _kind_icon(kind: str) -> str:
    k = kind or ""
    if "键盘" in k or k == "keyboard":
        return "keyboard"
    if "鼠标" in k or k == "mouse":
        return "mouse"
    return "device"


class LineIcon(QWidget):
    """线性描边类型图标：透明填充，仅用状态色描轮廓。"""

    def __init__(self, size: int = ICON_SIZE, parent=None):
        super().__init__(parent)
        self._kind = "device"
        self._color = QColor("#8E8E93")
        self.setFixedSize(size, size)

    def set_kind(self, kind: str):
        self._kind = kind
        self.update()

    def set_color(self, color):
        self._color = QColor(color)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pen = QPen(self._color)
        pen.setWidthF(1.5)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)

        if self._kind == "keyboard":
            p.drawRoundedRect(r, 3, 3)
            for ci in range(4):
                x = r.left() + 2.5 + ci * (r.width() - 5) / 3
                p.drawEllipse(QRectF(x, r.top() + 4, 2, 2))
            p.drawLine(QPointF(r.left() + 3, r.bottom() - 5),
                       QPointF(r.right() - 3, r.bottom() - 5))
        elif self._kind == "mouse":
            mr = r.adjusted(3, 0.5, -3, -0.5)
            p.drawEllipse(mr)
            p.drawLine(QPointF(mr.center().x(), mr.top() + 2),
                       QPointF(mr.center().x(), mr.bottom() - 2))
            p.drawLine(QPointF(mr.center().x() - 2, mr.top() + 3.5),
                       QPointF(mr.center().x() + 2, mr.top() + 3.5))
        else:
            p.drawRoundedRect(r.adjusted(2, 2, -2, -2), 3, 3)
            p.drawEllipse(QRectF(r.center().x() - 1.5, r.center().y() - 1.5, 3, 3))


class _StripItem(QWidget):
    """横条里的一个设备单元：图标 + 百分比。"""

    def __init__(self, pal, parent=None):
        super().__init__(parent)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        self.icon = LineIcon(ICON_SIZE)
        self.text = QLabel()
        self.text.setFont(_std_font(TEXT_POINT, bold=True))
        h.addWidget(self.icon)
        h.addWidget(self.text)
        self._pal = pal

    def set_data(self, it):
        level = it["level"]
        ok = level is not None
        color = self._pal["ring"] if ok else self._pal["offink"]
        self.icon.set_kind(_kind_icon(it.get("kind", "")))
        self.icon.set_color(color)
        self.text.setText(f"{level}%" if ok else "—")
        self.text.setStyleSheet(f"color:{color};")
        tip = it["name"]
        if it.get("status_text"):
            tip += f"\n{it['status_text']}"
        self.setToolTip(tip)


class BatteryCard(QWidget):
    """常驻桌面紧凑横条；退出时通过信号通知托盘关闭。"""

    quit_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedHeight(STRIP_H)
        self._drag_pos = QPoint()
        self._press_pos = QPoint()
        self._placed = False
        self._worker = None
        self._online_items = []
        self._offline_items = []
        self._user_hidden = False

        cfg = history.get_config()
        self._theme_pref = cfg.get("theme", "system")
        self._palette = THEMES[resolve_theme(self._theme_pref)]

        self._build_ui()
        # 保活：显示桌面 / Win+D 可能把顶层窗口最小化或隐藏；定时检测并恢复。
        self._keepalive = QTimer(self)
        self._keepalive.timeout.connect(self._recover_if_minimized)
        self._keepalive.start(500)
        # 首次进入读一次；之后仅点击横条刷新，不做定时轮询。
        QTimer.singleShot(150, self._refresh)

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 0, 14, 0)
        lay.setSpacing(18)
        self._row = QHBoxLayout()
        self._row.setSpacing(18)
        lay.addLayout(self._row)
        lay.addStretch()
        self._restyle()

    # ------------------------------------------------------------ 主题/配色
    def apply_theme(self, pref: str):
        """托盘菜单切换主题：持久化并重绘。"""
        self._theme_pref = pref
        self._palette = THEMES[resolve_theme(pref)]
        self._restyle()
        self._render_strip()
        self._set_dwm_border_color()
        self.update()

    def _set_dwm_border_color(self):
        """把 Windows 11 无边框窗口的系统描边设为卡片底色，消除白 / 黑边。"""
        try:
            dwm = ctypes.windll.dwmapi
            col = QColor(self._palette["bg"])
            r, g, b, _ = col.getRgb()
            bgra = b | (g << 8) | (r << 16)  # BGRA
            hwnd = ctypes.wintypes.HWND(int(self.winId()))
            # DWMWA_BORDER_COLOR = 34
            dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(ctypes.c_int(bgra)), 4)
        except Exception:
            pass

    def _restyle(self):
        self.update()

    def showEvent(self, e):
        super().showEvent(e)
        self._user_hidden = False
        self._set_dwm_border_color()
        if not self._placed:
            self._place_in_taskbar()
            self._placed = True

    def _place_in_taskbar(self):
        top, bottom, notify_left = _taskbar_geometry()
        self.setFixedHeight(bottom - top)
        self.adjustSize()
        x = notify_left - self.width() - 10
        y = top
        self.move(x, y)

    # --------------------------------------------------------------- 刷新
    def _refresh(self):
        if self._worker is not None and self._worker.isRunning():
            return
        self._worker = _RefreshWorker()
        self._worker.done.connect(self._render)
        self._worker.start()

    def refresh_now(self):
        """供托盘菜单外部调用。"""
        self._refresh()

    def _render(self, online, offline):
        self._online_items = online
        self._offline_items = offline
        self._render_strip()
        self.adjustSize()

    @staticmethod
    def _clear_layout(lay):
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w:
                w.setParent(None)
                w.deleteLater()

    def _render_strip(self):
        self._clear_layout(self._row)
        for it in self._online_items:
            item = _StripItem(self._palette)
            item.set_data(it)
            self._row.addWidget(item)
        if not self._online_items:
            empty = QLabel("无在线设备")
            empty.setStyleSheet(f"color:{self._palette['offink']};")
            empty.setFont(_std_font())
            self._row.addWidget(empty)

    # ------------------------------------------------------------- 背景
    def paintEvent(self, event):
        # 贴片融入任务栏：背景完全透明，只由内部图标 / 文字着色。
        pass

    # --------------------------------------------- Win+D / 显示桌面保活
    def nativeEvent(self, eventType, message):
        if eventType == "windows_generic_MSG":
            msg = ctypes.wintypes.MSG.from_address(int(message))
            if msg.message == WM_MINIMIZE or (
                msg.message == WM_SYSCOMMAND and msg.wParam == SC_MINIMIZE):
                _diag(f"收到最小化消息 wParam={msg.wParam:#x}")
                QTimer.singleShot(0, self._restore_from_desktop)
                return True, 0
            if msg.message == WM_SHOWWINDOW and msg.wParam == 0:
                _diag("收到 WM_SHOWWINDOW 隐藏")
        return super().nativeEvent(eventType, message)

    def mark_hidden(self):
        """托盘 / 右键主动隐藏：保活不再把它恢复。"""
        self._user_hidden = True

    def mark_shown(self):
        self._user_hidden = False

    def _is_win_visible(self) -> bool:
        """直接读 Win32 WS_VISIBLE 位；Qt isHidden 与底层状态可能不一致。"""
        try:
            return bool(ctypes.windll.user32.IsWindowVisible(int(self.winId())))
        except Exception:
            return not self.isHidden()

    def _restore_from_desktop(self):
        self.showNormal()
        self.raise_()
        try:
            ctypes.windll.user32.ShowWindow(int(self.winId()), 5)  # SW_SHOW
        except Exception:
            pass

    def _recover_if_minimized(self):
        if not self._user_hidden and (self.isMinimized() or not self._is_win_visible()):
            _diag(f"恢复: minimized={self.isMinimized()} winVisible={self._is_win_visible()}")
            self._restore_from_desktop()
        if self._theme_pref == "system":
            resolved = resolve_theme("system")
            if self._palette["bg"] != THEMES[resolved]["bg"]:
                self.apply_theme("system")

    # ------------------------------------------------------------- 拖动/点击
    def mousePressEvent(self, e: QMouseEvent):
        if e.button() == Qt.LeftButton:
            self._drag_pos = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._press_pos = e.globalPosition().toPoint()

    def mouseMoveEvent(self, e: QMouseEvent):
        if e.buttons() & Qt.LeftButton and not self._drag_pos.isNull():
            self.move(e.globalPosition().toPoint() - self._drag_pos)

    def mouseReleaseEvent(self, e: QMouseEvent):
        if e.button() == Qt.LeftButton and not self._press_pos.isNull():
            moved = (e.globalPosition().toPoint() - self._press_pos).manhattanLength()
            # 位移很小视为点击：点击横条触发一次手动刷新；拖动则不刷新。
            if moved < 5:
                self._refresh()
        self._drag_pos = QPoint()
        self._press_pos = QPoint()

    def closeEvent(self, e):
        e.ignore()
        self.mark_hidden()
        self.hide()

    # ----------------------------------------------------------- 右键菜单
    def contextMenuEvent(self, e):
        menu = QMenu(self)
        act_refresh = menu.addAction("立即刷新")
        act_hide = menu.addAction("隐藏卡片")
        menu.addSeparator()
        act_quit = menu.addAction("退出托盘")
        act = menu.exec(e.globalPos())
        if act == act_refresh:
            self._refresh()
        elif act == act_hide:
            self.mark_hidden()
            self.hide()
        elif act == act_quit:
            self.quit_requested.emit()
