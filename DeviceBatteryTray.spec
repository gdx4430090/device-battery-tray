# -*- mode: python ; coding: utf-8 -*-
import os

# PySide6 若装在短目录（Windows 长路径限制会让 PyInstaller 处理 Qt 资源失败），
# 用环境变量 DBT_QT_LIBS 指定，例如：$env:DBT_QT_LIBS="C:\pylibs"
QT_LIBS = os.environ.get("DBT_QT_LIBS", r"C:\pylibs")

# 应用图标（多尺寸 ico，由 resources\icon_src.png 生成）；相对 spec 所在目录，换机器不用改
APP_ICON = os.path.join(SPECPATH, "resources", "app.ico")

a = Analysis(
    ['monitor.py'],
    pathex=[QT_LIBS],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # 卡片/托盘用不到的 Qt 子模块，排除以减小体积。
    excludes=[
        'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets',
        'PySide6.QtWebEngineQuick', 'PySide6.QtQml', 'PySide6.QtQuick',
        'PySide6.QtQuick3D', 'PySide6.Qt3DCore', 'PySide6.Qt3DRender',
        'PySide6.QtMultimedia', 'PySide6.QtMultimediaWidgets',
        'PySide6.QtCharts', 'PySide6.QtPdf', 'PySide6.QtPdfWidgets',
        'PySide6.QtDesigner', 'PySide6.QtHelp', 'PySide6.QtBluetooth',
        'PySide6.QtSvg', 'PySide6.QtSvgWidgets', 'PySide6.QtSql',
        'PySide6.QtTest', 'PySide6.QtPrintSupport',
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='DeviceBatteryTray',
    icon=APP_ICON,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)