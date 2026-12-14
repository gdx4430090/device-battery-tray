# DeviceBatteryTray · 构建与运行说明

> Windows 常驻外设电量监控工具。本目录为 2026-12-06 从原会话临时目录迁移而来的**唯一开发副本**，后续开发都在这里进行。

## 一、目录结构

```
device-battery-tray\
├─ monitor.py                 主程序：HID 枚举、读电、托盘线程、菜单、图标绘制、点击切换
├─ widget.py                  桌面环形卡片（PySide6）
├─ devices.py                 设备识别 + 私有协议表（KNOWN_DEVICES / PROTOCOLS）
├─ history.py                 台账持久化、设备别名、config 配置读写
├─ DeviceBatteryTray.spec     PyInstaller 打包配置
├─ requirements.txt           运行期依赖（hidapi / pystray / pillow）
├─ README.md                  项目说明（早期版本）
├─ BUILD.md                   本文件
├─ resources\                 应用图标
│  ├─ icon_src.png            图标原图（1024，透明底）
│  ├─ app.ico                 多尺寸 ico（16–256），打包用
│  └─ icon_preview.png        各尺寸效果预览
├─ dist\                      成品与运行期数据
│  ├─ DeviceBatteryTray.exe   onefile 单文件 exe
│  ├─ device_history.json     台账（frozen 后按 sys.executable 定位）
│  ├─ battery.log             日志
│  └─ *.png                   早期界面截图
├─ tools\                     协议探针与抓包脚本（不参与打包）
│  ├─ probe_*.py              各设备的 HID 探测脚本
│  └─ cdp_*.py                CDP 挂钩官方 WebHID 页面抓协议
└─ legacy\                    历史备份源码
   ├─ monitor_strip_backup.py 横条紧凑版
   └─ widget_strip_backup.py  横条紧凑版卡片
```

## 二、环境

| 项 | 值 |
|---|---|
| Python | 3.13.18 |
| PyInstaller | 6.22.3 |
| PySide6 / shiboken6 | 6.12.0（装在 `C:\pylibs`，避开长路径限制） |
| hidapi / pystray / pillow / PyInstaller | 0.15.0 / 0.19.5 / 13.0.0 / 6.22.3（统一装在 `C:\pylibs`） |
| UPX | **未安装**（spec 里 `upx=True` 因此不生效，产物偏大） |

装 PySide6 到短目录的原因：Windows 长路径限制会让 PyInstaller 处理 Qt 资源时失败。

**依赖全部放 `C:\pylibs`（2026-12-12 调整）**：宿主 Python 运行时是托管底座，底座升级换 hash
时自带 site-packages 会被换掉，之前 `import hid` 直接报 `No module named 'hid'`。现在所有第三方包
一律 `--target C:\pylibs`，只依赖 `$env:PYTHONPATH="C:\pylibs"`，底座怎么变都不受影响。

```powershell
python -m pip install --target C:\pylibs PySide6==6.12.0
python -m pip install --target C:\pylibs hidapi==0.15.0 pystray==0.19.5 pillow==13.0.0
python -m pip install --target C:\pylibs pyinstaller==6.22.3
```

## 三、编译校验

```powershell
cd E:\Dev\device-battery-tray
$env:PYTHONPATH="C:\pylibs"
python -m py_compile monitor.py widget.py history.py devices.py
```

无输出即通过。

## 四、打包

打包前**先退出正在运行的实例**，否则 exe 被占用会写不进去。

```powershell
cd E:\Dev\device-battery-tray
Get-Process DeviceBatteryTray -ErrorAction SilentlyContinue | Stop-Process -Force
$env:PYTHONPATH="C:\pylibs"
python -m PyInstaller DeviceBatteryTray.spec --noconfirm
```

产物：`dist\DeviceBatteryTray.exe`（onefile，约 44 MB；旧版曾到 58 MB，因底座依赖变化所致）。

体积说明：装 UPX 并加入 PATH 后可压到约 43 MB；也能接受 58 MB 就不用装。`--clean` 只在怀疑缓存问题时用，重建很慢。

## 五、运行

- 源码直接跑（调试用）：

```powershell
cd E:\Dev\device-battery-tray
$env:PYTHONPATH="C:\pylibs"
python monitor.py
```

- 成品运行：双击 `启动托盘.bat`，或直接运行 `dist\DeviceBatteryTray.exe`。
- 桌面快捷方式：`D:\gaodx\Desktop\设备电量监控.lnk`（已于 2026-12-06 指向新路径）。
- 开机自启：启动文件夹里为 `DeviceBatteryTray.lnk.disabled`（**已停用**，改回 `.lnk` 即恢复）。

## 六、运行期数据

| 文件 | 位置规则 |
|---|---|
| `device_history.json` | 源码运行 → 脚本目录；frozen 运行 → `sys.executable` 所在目录（即 `dist\`） |
| `battery.log` | 同上 |

`battery.log` **追加写**（每轮刷新前加 `===== 时间 =====` 分隔），超过 512 KB 轮转成 `battery.log.1`。
以前用覆写模式，会把 `[中枢]` / `[退出]` 这类事件行冲掉，排查时看不到现场，所以改成追加。

## 七、探针脚本

`tools\` 下的脚本依赖根目录模块，运行时把根目录加入 PYTHONPATH：

```powershell
cd E:\Dev\device-battery-tray\tools
$env:PYTHONPATH="E:\Dev\device-battery-tray;C:\pylibs"
python probe_ugreen.py
```

## 八、应用图标

图标文件：`resources\app.ico`（由 `icon_src.png` 生成的 16/20/24/32/40/48/64/128/256 多尺寸 ico）。spec 里按**相对路径** `os.path.join(SPECPATH, "resources", "app.ico")` 指定，换机器不用改；Qt 库路径用环境变量 `DBT_QT_LIBS`（默认 `C:\pylibs`）。

替换图标的流程：

1. 把新图存成 `resources\icon_src.png`（建议 1024×1024、透明底、主体留 2% 边距）
2. 重新生成 ico（裁透明边 → 正方形 → 多尺寸重采样）
3. `python -m PyInstaller DeviceBatteryTray.spec --noconfirm`
4. 若桌面快捷方式单独指定了图标，需改 `IconLocation` 为 `dist\DeviceBatteryTray.exe,0`，再执行 `ie4uinit.exe -show` 刷新缓存

注意：托盘里那个图标**不是**这个应用图标，是 `monitor.py` 按设备类型实时绘制的（键盘方 / 鼠标圆 / 耳机半圆 / 手柄横线），两者互不影响。

## 九、退出流程（2026-12-12 修复卡死）

老版本点"退出"经常卡住，且任务管理器里分不清该结束哪个进程。根因两个，叠加才卡死：

1. **pystray 自锁**：菜单回调本身跑在图标的 Win32 消息循环线程里，回调里直接 `icon.stop()`，而 `stop()` 要等这个消息循环退出 → 自己等自己。日志表现为停在"准备退出"不再往后走。
2. **QThread 未收尾**：卡片的 `_RefreshWorker`（QThread）可能正在读设备，Qt 事件循环退出时线程还在跑，进程被拖住（严重时报 `QThread: Destroyed while thread is still running`）。

现在的做法（`monitor.py` 的 `on_quit` / `_quit_worker`、`widget.py` 的 `stop_worker`）：

- `on_quit` 只做一件事：置 `_quitting` 幂等标志，然后起一个 daemon 线程，**立刻返回**，不碰 `icon.stop()`。
- `_quit_worker` 先去起一个 3 秒看门狗 `threading.Timer(3.0, os._exit(0))`，然后按序：`card.stop_worker()`（QThread `wait(2000)`）→ `icon.stop()`（在非回调线程，消息循环能收到退出消息）→ `QMetaObject.invokeMethod(app, "quit", QueuedConnection)` 退 Qt → 1.5 s 后 `os._exit(0)` 兜底。每步写 `[退出] …` 进 `battery.log`。
- 托盘菜单退出、卡片右键退出走的是同一个入口，`_quitting` 保证重复点击不会重入。

实测：两种触发方式都是瞬间结束（`app.exec` 返回 0.0s），日志出现 `[退出] 刷新线程已停止` / `[退出] 托盘已停止` / `[退出] 已请求 Qt 退出` 三行即正常。

排查手法：若再卡死，先看 `dist\battery.log` 的 `[退出]` 停在哪一行——停在"刷新线程"前后就是 QThread 没停，停在"托盘"前后就是 pystray 消息循环没退。真卡死时任务管理器结束**子进程**（ParentProcessId 指向另一个同名进程的那个）最有效，父进程会跟着退。注销/关机也走这条退出路径，3 秒看门狗兜底。

## 十、中枢对接与单实例（2026-12-12）

按《AI服务中枢 / 08_应用接入规范》实现，代码全在 `hub.py`，细节见 `docs\中枢接入.md`。

- **单实例**：`Global\device-battery-tray-single` 命名互斥体。抢不到的进程会 `SetEvent` 唤起主实例卡片、上报 `already_running`、`exit(0)`；互斥体句柄**不手动关**，随进程释放，所以"中枢停止后立刻重启"不会被残留锁挡住。
- **激活**：走规范 §2.3 的方式 B（命名事件 + 主实例自己响应），不用 `FindWindowW` 抢前台——卡片是无边框 `Qt.Tool` 窗口，标题不可靠且会撞 Windows 前台锁。**默认响应是"无提示"**（只写 `[激活]` 日志 + 复报状态）；配置里 `flash_on_activate: true` 才闪托盘图标，`card_on_activate: true` 才弹卡片（`device_history.json` 的 `config` 段）。
- **自报**：`POST {DEVHUB_BASE}/api/apps/{sid}/report`，默认 `http://127.0.0.1:8766`。**路径里的 `{sid}` 是中枢生成的登记 id（本例 `devicebatterytray`），不等于 body 里的 `app`**——`hub.resolve_sid()` 会读 `E:\Dev\ServerManager\apps.json` 按 exe 名匹配，或用 `DEVHUB_SID` 直接指定。
- **上报时机**：`refresh()` 每轮心跳报 `ready` / `degraded`（一台都没读到）；第二实例**先报 `already_running` 再唤起主实例**（反了会被覆盖）；退出报 `stopped`（timeout 0.6s）。
- **best-effort**：中枢没起、sid 对不上一律静默，只在 `battery.log` 记一行 `[中枢] report xxx → 404`。

`--dump` 模式不参与单实例判定（它只是查设备的命令行工具）。打包无需额外配置，`hub.py` 被 `monitor.py` 直接 import，PyInstaller 自动收进去。

## 十一、注意事项

- 托盘图标在 Windows 上只有约 16px 可见区域，形状 + 数字是实测能做到的最优方案，不要再试图放大。
- 托盘左键 = 切到下一台并刷新（菜单首项 `default=True`），右键才是完整菜单。
- 新增设备协议：在 `devices.py` 的 `PROTOCOLS` 里加条目，`calibrated=False` 表示读数尚未用官方数字复核，界面会标"待复核/待校准"。
- 已确认读不到电量的设备不要再花时间逆向，清单见 Obsidian 笔记《外设电量监控托盘_VibeCoding记录》。
- onefile 模式运行时固定出现**两个同名进程**（父 = 解包引导，子 = 真正干活，内存约 10 MB / 70 MB）。想区分只能改 onedir 打包，或给 exe 加版本信息（FileDescription）；目前不改，因为退出已经不会卡死了。