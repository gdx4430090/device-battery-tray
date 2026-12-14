# -*- coding: utf-8 -*-
"""macOS 风格桌面电量悬浮卡片（PySide6）。

复用 monitor 的枚举/协议解析；后台线程刷新，主线程渲染。
无边框、不置顶、可拖动；托盘菜单可显隐；右键菜单可刷新/隐藏/退出。

布局：顶部「在线（N）/ 离线（N）」分段标签；在线设备横向并排，固定
三槽、不足补灰色占位；名称单行省略号、悬停全名；环内类型图标 + 百分比。
离线设备纵向列表。

主题：浅色 / 深色 / 随系统，配色集中在 THEMES；托盘菜单切换后即时生效。
"""
import ctypes
import ctypes.wintypes
import traceback

from PySide6.QtCore import Qt, QThread, Signal, QPoint, QTimer, QRectF, Slot
from PySide6.QtGui import QColor, QBrush, QPainter, QPen, QMouseEvent, QFont
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame,
    QMenu, QScrollArea, QApplication, QPushButton, QButtonGroup,
    QInputDialog,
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


REFRESH_INTERVAL_DEFAULT = 30  # 秒；可在托盘菜单配置

FONT_FAMILY = "Microsoft YaHei UI"
BASE_POINT = 11  # 与环内百分比字号一致；卡片文字统一用这个字号


def _std_font(point: int = BASE_POINT) -> QFont:
    f = QFont(FONT_FAMILY, point)
    f.setBold(False)
    return f

CARD_WIDTH = 408
UNIT_W = 120                # 每个在线单元宽度（三槽并排）
SLOT_COUNT = 3              # 在线固定槽位数，不足补灰色占位
ONLINE_UNIT_H = 136
OFFLINE_ROW_H = 36
MAX_HEIGHT = 520

# 两套色板；system 由注册表解析到 light/dark
THEMES = {
    "light": {
        "bg": "#F9F9FB",
        "ink": "#1D1D1F",
        "subink": "#6E6E73",      # 环内百分比 / 次要文字
        "offink": "#AEB0B5",
        "track": "#E5E5EA",
        "accent": "#248A3D",      # 状态文字（深绿，浅底上可读）
        "ring": "#34C759",        # 环填充绿
        "tab_bg": "#EFEFF2",
        "tab_active": "#FFFFFF",
    },
    "dark": {
        "bg": "#1C1C1E",
        "ink": "#F2F2F7",
        "subink": "#98989F",
        "offink": "#6E6E73",
        "track": "#38383A",
        "accent": "#30D158",
        "ring": "#30D158",
        "tab_bg": "#2C2C2E",
        "tab_active": "#3A3A3C",
    },
}

SCROLLBAR_QSS = """
QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 8px; margin: 2px 6px; }
QScrollBar::handle:horizontal { background:#D1D1D6; border-radius:4px; min-width:32px; }
QScrollBar::handle:horizontal:hover { background:#B9B9C0; }
QScrollBar:vertical { background: transparent; width: 8px; margin: 4px 2px; }
QScrollBar::handle:vertical { background:#D1D1D6; border-radius:4px; min-height:28px; }
QScrollBar::handle:vertical:hover { background:#B9B9C0; }
QScrollBar::add-line, QScrollBar::sub-line {
    height:0px; width:0px; background:transparent; border:none;
}
QScrollBar::add-page, QScrollBar::sub-page { background:transparent; }
"""

ARROW_QSS = """
QPushButton{background:#EFEFF2;color:#6E727D;border:none;border-radius:12px;
    font-family:"Microsoft YaHei UI";font-size:14px;min-width:24px;max-width:24px;
    min-height:24px;max-height:24px;}
QPushButton:hover{background:#E2E2E7;color:#1D1D1F;}
"""

WM_MINIMIZE = 0x0006
WM_SYSCOMMAND = 0x0112
SC_MINIMIZE = 0xF020
WM_SHOWWINDOW = 0x0018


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
    """把 system/light/dark 偏好解析为具体 light 或 dark。"""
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


class RingProgress(QWidget):
    """环形电量条：环内上方类型图标、下方百分比；无可信电量时显示“—”。"""

    def __init__(self, level, charging=None, kind="", palette=None, parent=None):
        super().__init__(parent)
        self._level = level
        self._charging = charging
        self._kind = kind
        self._palette = palette or THEMES["light"]
        self.setFixedSize(72, 72)

    def set_palette(self, palette):
        self._palette = palette
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pal = self._palette
        rect = QRectF(self.rect()).adjusted(7, 7, -7, -7)
        pen = QPen()
        pen.setWidth(6)
        pen.setCapStyle(Qt.RoundCap)

        pen.setColor(QColor(pal["track"]))
        p.setPen(pen)
        p.drawEllipse(rect)

        if self._level is not None:
            col = QColor(*monitor.state_color(self._level, self._charging))
            pen.setColor(col)
            p.setPen(pen)
            span = int(360 * max(0, min(100, self._level)) / 100)
            p.drawArc(rect, 90 * 16, -span * 16)
            center_text = f"{self._level}%"
        else:
            center_text = "—"

        # 中心：类型图标在上，百分比在下；百分比不加粗、用次要色
        icon_color = QColor(pal["subink"]) if self._level is None else QColor(pal["ring"])
        icon_rect = QRectF(rect.center().x() - 8, rect.top() + 7, 16, 16)
        self._draw_kind(p, icon_rect, icon_color, QColor(pal["bg"]))
        text_rect = QRectF(rect.left(), rect.center().y() + 1, rect.width(), 16)
        p.setPen(QColor(pal["subink"]))
        p.setFont(_std_font())
        p.drawText(text_rect, Qt.AlignCenter, center_text)

    def _draw_kind(self, p: QPainter, r: QRectF, color: QColor, bg: QColor):
        """面性（实心填充）剪影；镂空处用卡片底色透出。"""
        kind = _kind_icon(self._kind)
        p.setPen(Qt.NoPen)
        if kind == "keyboard":
            p.setBrush(QBrush(color))
            p.drawRoundedRect(r, 3, 3)
            p.setBrush(QBrush(bg))
            for ci in range(4):
                x = r.left() + 1.5 + ci * 3.5
                p.drawRoundedRect(QRectF(x, r.top() + 3.5, 2.5, 2.5), 1, 1)
            p.drawRoundedRect(QRectF(r.left() + 1.5, r.bottom() - 5.5, 2.5, 2.5), 1, 1)
            p.drawRoundedRect(QRectF(r.right() - 4, r.bottom() - 5.5, 2.5, 2.5), 1, 1)
            p.drawRoundedRect(
                QRectF(r.center().x() - 4, r.bottom() - 5.5, 8, 2.5), 1, 1)
        elif kind == "mouse":
            mr = r.adjusted(2.5, 1, -2.5, -1)
            midy = mr.center().y()
            p.setBrush(QBrush(color))
            p.drawEllipse(mr)
            p.setBrush(QBrush(bg))
            p.drawRect(QRectF(mr.center().x() - 0.5, mr.top() + 2,
                              1, midy - mr.top() - 2))
            p.drawEllipse(QRectF(mr.center().x() - 1.25, mr.top() + 3.5, 2.5, 4))
            p.drawRect(QRectF(mr.left() + 2, midy + 1.5,
                              mr.width() - 4, 1))
        else:
            p.setBrush(QBrush(color))
            p.drawRoundedRect(r.adjusted(3, 2, -3, -2), 3, 3)


class BatteryCard(QWidget):
    """常驻桌面悬浮电量卡片；退出时通过信号通知托盘关闭。"""

    quit_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setFixedWidth(CARD_WIDTH)
        self.setMinimumHeight(150)
        self._drag_pos = QPoint()
        self._placed = False
        self._worker = None
        self._tab = "online"
        self._online_items = []
        self._offline_items = []
        self._user_hidden = False  # 用户主动隐藏时，保活不强行恢复

        cfg = history.get_config()
        self._theme_pref = cfg.get("theme", "system")
        self._palette = THEMES[resolve_theme(self._theme_pref)]
        self._interval = max(1, int(cfg.get("refresh_seconds", REFRESH_INTERVAL_DEFAULT)))

        self._build_ui()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh)
        self._timer.start(self._interval * 1000)
        # 保活：显示桌面 / Win+D 可能把顶层窗口最小化或隐藏；定时检测并恢复。
        self._keepalive = QTimer(self)
        self._keepalive.timeout.connect(self._recover_if_minimized)
        self._keepalive.start(500)
        QTimer.singleShot(150, self._refresh)

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        tab_row = QHBoxLayout()
        tab_row.setSpacing(8)
        self._btn_online = QPushButton()
        self._btn_offline = QPushButton()
        for btn in (self._btn_online, self._btn_offline):
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFlat(True)
            btn.setFont(_std_font())
        self._btn_online.setChecked(True)
        group = QButtonGroup(self)
        group.setExclusive(True)
        group.addButton(self._btn_online)
        group.addButton(self._btn_offline)
        self._btn_online.clicked.connect(lambda: self._switch_tab("online"))
        self._btn_offline.clicked.connect(lambda: self._switch_tab("offline"))
        tab_row.addWidget(self._btn_online)
        tab_row.addWidget(self._btn_offline)
        lay.addLayout(tab_row)

        content = QHBoxLayout()
        content.setSpacing(6)
        self._btn_prev = QPushButton("‹")
        self._btn_next = QPushButton("›")
        for btn in (self._btn_prev, self._btn_next):
            btn.setStyleSheet(ARROW_QSS)
            btn.setCursor(Qt.PointingHandCursor)
        self._btn_prev.clicked.connect(lambda: self._scroll_by(-UNIT_W))
        self._btn_next.clicked.connect(lambda: self._scroll_by(UNIT_W))
        content.addWidget(self._btn_prev)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setStyleSheet(SCROLLBAR_QSS)
        self._body = QWidget()
        body_lay = QVBoxLayout(self._body)
        body_lay.setContentsMargins(2, 2, 2, 2)
        body_lay.setSpacing(6)
        self._online_box = QWidget()
        self._online_layout = QHBoxLayout(self._online_box)
        self._online_layout.setContentsMargins(0, 0, 0, 0)
        self._online_layout.setSpacing(8)
        self._offline_box = QWidget()
        self._offline_layout = QVBoxLayout(self._offline_box)
        self._offline_layout.setContentsMargins(0, 0, 10, 0)
        self._offline_layout.setSpacing(6)
        body_lay.addWidget(self._online_box)
        body_lay.addWidget(self._offline_box)
        self._offline_box.hide()
        self._scroll.setWidget(self._body)
        content.addWidget(self._scroll, 1)
        content.addWidget(self._btn_next)
        lay.addLayout(content, 1)

        self._restyle()

    # ------------------------------------------------------------ 主题/配色
    def apply_theme(self, pref: str):
        """托盘菜单切换主题：持久化并重绘。"""
        self._theme_pref = pref
        self._palette = THEMES[resolve_theme(pref)]
        self._restyle()
        self._render_body()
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

    def set_refresh_interval(self, seconds: int):
        """调整自动刷新周期（秒），立即生效并持久化。"""
        self._interval = max(1, int(seconds))
        history.set_config(refresh_seconds=self._interval)
        self._timer.stop()
        self._timer.start(self._interval * 1000)

    def _restyle(self):
        pal = self._palette
        # 底色由 paintEvent 的圆角矩形绘制，内部容器保持透明，避免直角盖住圆角
        self._body.setStyleSheet("background: transparent;")
        for btn, active in ((self._btn_online, self._tab == "online"),
                            (self._btn_offline, self._tab == "offline")):
            btn.setStyleSheet(self._tab_qss(active))
        self.update()

    def _tab_qss(self, active: bool) -> str:
        pal = self._palette
        if active:
            return (
                f"QPushButton{{background:{pal['tab_active']};color:{pal['ink']};"
                f"border-radius:8px;padding:6px 0;}}"
                f"QPushButton:hover{{background:{pal['track']};}}"
            )
        return (
            f"QPushButton{{background:{pal['tab_bg']};color:{pal['subink']};"
            f"border-radius:8px;padding:6px 0;}}"
            f"QPushButton:hover{{color:{pal['ink']};}}"
        )

    def showEvent(self, e):
        super().showEvent(e)
        self._user_hidden = False
        self._set_dwm_border_color()
        if not self._placed:
            self._place_top_right()
            self._placed = True

    def _place_top_right(self):
        screen = QApplication.primaryScreen().availableGeometry()
        x = screen.right() - self.width() - 24
        y = screen.top() + 80
        self.move(x, y)

    # --------------------------------------------------------------- 刷新
    def _refresh(self):
        if self._worker is not None and self._worker.isRunning():
            return
        self._worker = _RefreshWorker()
        self._worker.done.connect(self._render)
        self._worker.start()

    def _switch_tab(self, which: str):
        if self._tab == which:
            return
        self._tab = which
        self._restyle()
        self._render_body()
        self._fit_height()

    def _render(self, online, offline):
        self._online_items = online
        self._offline_items = offline
        self._sync_tab_buttons()
        self._render_body()
        self._fit_height()
        self._scroll.horizontalScrollBar().setValue(0)
        self._scroll.verticalScrollBar().setValue(0)

    def _sync_tab_buttons(self):
        self._btn_online.setText(f"在线（{len(self._online_items)}）")
        self._btn_offline.setText(f"离线（{len(self._offline_items)}）")
        self._btn_online.setChecked(self._tab == "online")
        self._btn_offline.setChecked(self._tab == "offline")

    @staticmethod
    def _clear_layout(lay):
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w:
                w.setParent(None)
                w.deleteLater()

    def _render_body(self):
        pal = self._palette
        if self._tab == "online":
            self._online_box.show()
            self._offline_box.hide()
            self._clear_layout(self._online_layout)
            items = self._online_items
            # 固定三槽：真实设备填前 N，剩余补灰色占位
            for i in range(SLOT_COUNT):
                if i < len(items):
                    self._online_layout.addWidget(self._make_online_unit(items[i]))
                else:
                    self._online_layout.addWidget(self._make_placeholder())
            self._online_layout.addStretch()
            need_scroll = len(items) > SLOT_COUNT
            self._btn_prev.setVisible(need_scroll)
            self._btn_next.setVisible(need_scroll)
            self._scroll.setHorizontalScrollBarPolicy(
                Qt.ScrollBarAsNeeded if need_scroll else Qt.ScrollBarAlwaysOff)
            self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        else:
            self._offline_box.show()
            self._online_box.hide()
            self._clear_layout(self._offline_layout)
            items = self._offline_items
            if items:
                for it in items:
                    self._offline_layout.addWidget(self._make_offline_row(it))
            else:
                self._add_empty(self._offline_layout, "暂无离线历史设备")
            self._btn_prev.setVisible(False)
            self._btn_next.setVisible(False)
            self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)

    def _add_empty(self, lay, text: str):
        empty = QLabel(text)
        empty.setAlignment(Qt.AlignCenter)
        empty.setStyleSheet(f"color:{self._palette['subink']}; padding:24px 0;")
        empty.setFont(_std_font())
        lay.addWidget(empty)

    def _fit_height(self):
        if self._tab == "online":
            h = 30 + ONLINE_UNIT_H + 24
        else:
            h = 30 + len(self._offline_items) * OFFLINE_ROW_H + 24
        self.setFixedHeight(min(MAX_HEIGHT, max(150, h)))
        lay = self._online_layout if self._tab == "online" else self._offline_layout
        lay.activate()
        self.updateGeometry()
        QApplication.processEvents()

    def _scroll_by(self, delta: int):
        bar = self._scroll.horizontalScrollBar()
        bar.setValue(bar.value() + delta)

    # ----------------------------------------------------------- 设备单元
    def _make_online_unit(self, it):
        pal = self._palette
        unit = QWidget()
        unit.setFixedWidth(UNIT_W)
        v = QVBoxLayout(unit)
        v.setContentsMargins(2, 6, 2, 6)
        v.setSpacing(6)

        ring_row = QHBoxLayout()
        ring_row.setAlignment(Qt.AlignCenter)
        ring = RingProgress(it["level"], it.get("charging"), it.get("kind", ""), pal)
        ring_row.addWidget(ring)
        v.addLayout(ring_row)

        name = QLabel()
        name.setAlignment(Qt.AlignCenter)
        name.setCursor(Qt.PointingHandCursor)
        name.setStyleSheet(f"color:{pal['ink']};")
        name.setFont(_std_font())
        elided = name.fontMetrics().elidedText(it["name"], Qt.ElideRight, UNIT_W - 4)
        name.setText(elided)
        name.setToolTip(it["name"])
        name.mousePressEvent = lambda e, it=it, lbl=name: self._rename_device(it, lbl)
        v.addWidget(name)

        # 环内已显示百分比，状态行标注充电 / 待校准 / 有线；读不到时显示兜底提示
        st = it["status_text"]
        if "读数待校准" in st:
            status_text, status_color = "待校准", pal["accent"]
        elif st == "充电中":
            status_text, status_color = "充电中", pal["accent"]
        elif "有线" in st:
            status_text, status_color = st, pal["accent"]
        elif it["level"] is None:
            status_text, status_color = "读取失败", pal["offink"]
        else:
            status_text, status_color = "", pal["subink"]
        status = QLabel(status_text)
        status.setAlignment(Qt.AlignCenter)
        status.setStyleSheet(f"color:{status_color};")
        status.setFont(_std_font())
        status.setToolTip(st)
        v.addWidget(status)
        return unit

    def _make_placeholder(self):
        pal = self._palette
        unit = QWidget()
        unit.setFixedWidth(UNIT_W)
        v = QVBoxLayout(unit)
        v.setContentsMargins(2, 6, 2, 6)
        v.setSpacing(6)
        ring_row = QHBoxLayout()
        ring_row.setAlignment(Qt.AlignCenter)
        ring = RingProgress(None, None, "", pal)
        ring_row.addWidget(ring)
        v.addLayout(ring_row)
        ph = QLabel("空闲")
        ph.setAlignment(Qt.AlignCenter)
        ph.setStyleSheet(f"color:{pal['offink']};")
        ph.setFont(_std_font())
        v.addWidget(ph)
        return unit

    def _rename_device(self, it, lbl: QLabel):
        text, ok = QInputDialog.getText(
            self, "修改设备名称", "设备名称：", text=it["name"]
        )
        if not ok:
            return
        text = text.strip()
        history.set_alias(it["key"], text)
        it["name"] = text or lbl.text()
        lbl.setText(lbl.fontMetrics().elidedText(it["name"], Qt.ElideRight, UNIT_W - 4))
        lbl.setToolTip(it["name"])

    def _make_offline_row(self, it):
        pal = self._palette
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(8, 6, 8, 6)
        dot = QLabel("●")
        dot.setStyleSheet(f"color:{pal['offink']};")
        dot.setFont(_std_font(10))
        h.addWidget(dot)
        name = QLabel()
        name.setStyleSheet(f"color:{pal['subink']};")
        name.setFont(_std_font())
        name.setToolTip(it["name"])
        # 名字限宽省略，避免长名挤压右侧时间
        elided = name.fontMetrics().elidedText(it["name"], Qt.ElideRight, 228)
        name.setText(elided)
        h.addWidget(name, 1)
        raw = it["last_seen"]
        short = raw[5:16].replace("T", " ") if len(raw) >= 16 else raw
        last = QLabel(short)
        last.setStyleSheet(f"color:{pal['offink']};")
        last.setFont(_std_font(10))
        h.addWidget(last)
        return row

    # ------------------------------------------------------------- 背景
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        bg = QColor(self._palette["bg"])
        p.setPen(Qt.NoPen)
        # 透明背景下只画圆角矩形，四角透出桌面，形成真正的圆角外形
        p.setBrush(QBrush(bg))
        p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 20, 20)

    # --------------------------------------------- Win+D / 显示桌面保活
    def nativeEvent(self, eventType, message):
        # 拦截最小化：显示桌面（Win+D）会把顶层窗口最小化，这里收到后立即
        # 恢复显示并置顶，避免卡片从桌面消失。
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

    def _restore_from_desktop(self):
        self.showNormal()
        self.raise_()

    def _recover_if_minimized(self):
        # 非用户主动隐藏时，被显示桌面 / Win+D 最小化或隐藏则恢复；
        # 不主动置顶，避免卡片遮挡其他窗口。
        if not self._user_hidden and (self.isMinimized() or self.isHidden()):
            _diag(f"恢复: minimized={self.isMinimized()} hidden={self.isHidden()}")
            self._restore_from_desktop()
        # 随系统：检测系统明暗是否变化，变了立即重刷主题。
        if self._theme_pref == "system":
            resolved = resolve_theme("system")
            if self._palette["bg"] != THEMES[resolved]["bg"]:
                self.apply_theme("system")

    # ------------------------------------------------------------- 拖动
    def mousePressEvent(self, e: QMouseEvent):
        if e.button() == Qt.LeftButton:
            self._drag_pos = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e: QMouseEvent):
        if e.buttons() & Qt.LeftButton and not self._drag_pos.isNull():
            self.move(e.globalPosition().toPoint() - self._drag_pos)

    def mouseReleaseEvent(self, e: QMouseEvent):
        self._drag_pos = QPoint()

    @Slot()
    def activate_from_hub(self):
        """被中枢「激活」或第二实例唤起时调用：把卡片显出来并压到最前。

        必须是 @Slot，外部用 QMetaObject.invokeMethod 跨线程投递。
        """
        self._user_hidden = False
        self.show()
        self.raise_()
        self.activateWindow()

    def stop_worker(self):
        """退出前调用：等后台刷新线程结束，最多等 2 秒。

        必须在退 Qt 事件循环之前调用，否则 QThread 仍在运行时会拖住进程退出。
        """
        w = self._worker
        if w is not None and w.isRunning():
            w.wait(2000)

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


