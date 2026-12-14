# DeviceBatteryTray · 外设电量托盘

Windows 桌面的外设电量小工具：常驻托盘，读键盘/鼠标/耳机的 HID 私有协议拿真实电量，桌面浮一张环形电量卡片。

![桌面电量卡片](docs/images/card.png)

> 为什么不用系统自带的电池信息？因为 2.4G 接收器 + 厂商私有协议的外设，Windows 根本不暴露电量。
> 这个项目的工作量 90% 在**逆向各家私有协议**，剩下 10% 才是画界面。

## 能做什么

- 枚举在线 HID 设备，按 `VID:PID` 把同一接收器的多个接口聚合成一台
- 对已打通协议的设备发查询帧、解析电量与充电状态；未校准的会标注"待校准"而不是假装准确
- 托盘显示：**图标形状表示设备类型**（键盘方 / 鼠标圆 / 耳机半圆 / 手柄横线），下方数字是电量；左键切换设备，右键出完整菜单
- 桌面环形电量卡片：在线/离线双标签，macOS 风格深色主题，可拖动、可隐藏
- 后台 30 秒静默轮询，历史设备离线后仍保留台账
- **任意入口只允许一个实例**：双击 exe、开机自启、被本地中枢拉起，都走命名互斥体判唯一；第二次启动不会多开进程，而是把已有实例的卡片唤出来
- 退出干净：菜单退出、卡片右键退出都在 1 秒内结束（细节见 `BUILD.md` 第九节）

## 已支持设备

| 设备 | VID:PID | 状态 |
|---|---|---|
| 迈从 G75 V2 | `3837:3033` | ✅ 已用官方驱动数字校准（含充电位解析） |
| 迈从 G75 V2（8K 链路） | `3837:2021` | 🟡 协议已接入，读数待复核 |
| 贱驴 RSR7 Ultra | `362D:D028` | ✅ 已对齐官方显示值 |
| Chilkey Glacier LW 8K L | `373E:0044/0045` | 🟡 走 feature 通道，需 `HidD_GetFeature` |
| NuPhy Node 100 LP | `19F5:1037` | ✅ 已校准（双态：放电 / 充电） |
| imk60 | `1027:0727` | — 无电量通道，固定报 100% |
| 绿联 / 雷柏 / 多彩等 5 台 | 见 `docs/协议逆向记录.md` | ⛔ 已验证读不到，别再试 |

协议细节、CDP 抓包方法、每台设备的字节偏移都在 [`docs/协议逆向记录.md`](docs/协议逆向记录.md)。

## 与本地应用中枢对接

如果你本地跑着一个「应用中枢」（统一启停本地小工具的服务），本工具按
《08_应用接入规范》实现了两条契约：

- **单实例**：`Global\device-battery-tray-single` 命名互斥体，抢不到的实例负责唤醒已有实例的卡片后退出
- **状态自报**：启动报 `ready` / `degraded`，第二实例报 `already_running`，退出报 `stopped`，上报到
  `POST /api/apps/{sid}/report`（`{sid}` 是中枢登记时生成的 id，如 `devicebatterytray`，不是本项目的 `app` 名；
  地址用 `DEVHUB_BASE` 覆盖，默认 `http://127.0.0.1:8766`）

中枢没起或端点没实现时一律静默降级，不影响工具本身。接入细节、登记命令与排障见
[`docs/中枢接入.md`](docs/中枢接入.md)。

## 环境要求

- **Windows 10 / 11**（托盘图标与 Win32 消息循环走 Windows 路径，未适配 macOS / Linux）
- **Python 3.13**（3.11+ 理论可用，未逐一测；`hidapi` 的 wheel 需与 Python 版本匹配）

## 安装依赖

```powershell
git clone https://github.com/gdx4430090/device-battery-tray.git
cd device-battery-tray
python -m pip install -r requirements.txt
```

如果 `pip install PySide6` 因为 **Windows 长路径限制**失败，把 Qt 装到短目录，构建时用环境变量指过去：

```powershell
python -m pip install --target C:\pylibs PySide6==6.12.0
$env:DBT_QT_LIBS = "C:\pylibs"        # spec 默认就找 C:\pylibs，改路径时用这个变量
```

## 源码运行

```powershell
python monitor.py            # 托盘常驻
python monitor.py --dump     # 只打印枚举到的设备与电量，不起界面（排查用）
```

`--dump` 是最有用的入口：新设备读不到电量时，先用它确认设备有没有被枚举到、集合对不对，再去动协议。

## 打包成单文件 exe

```powershell
Get-Process DeviceBatteryTray -ErrorAction SilentlyContinue | Stop-Process -Force   # 先停旧实例，否则 exe 被占用
python -m PyInstaller DeviceBatteryTray.spec --noconfirm
```

产物在 `dist\DeviceBatteryTray.exe`（onefile，约 44 MB，内嵌 Python 与 Qt，目标机器不用装环境）。

几点说明：

- `DeviceBatteryTray.spec` 里只保留了**相对路径**（图标相对 spec 目录）和一个可选环境变量 `DBT_QT_LIBS`，换机器基本不用改
- 想更小：装 [UPX](https://upx.github.io/) 并加入 `PATH`，spec 里 `upx=True` 才会真正生效
- onefile 运行时会出现**两个同名进程**（父进程负责解包引导，子进程是本体）。用任务管理器结束**子进程**（PPID 指向另一个同名进程的那个），父进程会跟着退

## 目录结构

```
device-battery-tray/
├─ monitor.py               托盘主体：HID 枚举、协议查询、菜单、退出流程
├─ widget.py                桌面环形电量卡片（PySide6）
├─ hub.py                   应用中枢对接：单实例互斥体 + 激活通道 + 状态自报
├─ devices.py               设备对照表 + 协议表 PROTOCOLS（核心资产）
├─ history.py               历史台账与配置读写（json）
├─ DeviceBatteryTray.spec   PyInstaller 打包配置
├─ resources/               应用图标（icon_src.png / app.ico / 各尺寸预览）
├─ tools/                   协议探针脚本（probe_*.py、cdp_*.py），不参与打包
├─ legacy/                  被替换掉的旧版界面源码备份
├─ docs/                    协议逆向记录、中枢接入说明、发布说明、README 配图
├─ BUILD.md                 构建、依赖、退出流程排查、中枢对接
└─ requirements.txt
```

## 运行期数据

程序把状态写在 **exe 同级目录**（源码运行时就是项目根目录）：

- `device_history.json`——设备台账与配置（主题、刷新间隔、自定义名称）
- `battery.log`——每次刷新的读数日志，也是排查问题的第一现场

这两个文件已被 `.gitignore` 排除，**别提交**：里面会有你的设备名、SN 和历史使用记录。

## 常见问题

**枚举得到设备但读不到电量**
先确认是不是干电池款（没有电量通道，读不到是正常的，不是 bug），再对照 `docs/协议逆向记录.md` 里已判死的清单。新设备的上手顺序：`--dump` 看集合 → `tools/probe_*.py` 试发查询帧 → 用官方驱动的 WebHID 页面 CDP 抓包反推偏移。

**插着线电量不涨**
多数私有协议里"插着线"不等于"在充电"，充电位和电量是两个字段。确认充电位有没有置起来，以及是不是只插了数据线没接供电（换主板后置 USB 口试试）。

**退出时卡住 / 进程杀不掉**
见 `BUILD.md` 第九节，那里记了这个坑的完整成因（pystray 消息循环自锁 + QThread 未收尾）和现在的退出流程。

**托盘图标糊**
Windows 通知区只给约 16px 可见区域，这是系统限制，不是渲染问题。

## 说明

- 只读不写：对设备只发查询帧，不做任何配置写入
- 协议实现来自本机实测抓包，固件版本不同可能导致偏移不一致；标"待校准"的就是还没跟官方数字核对过的
- 代码为自用工具，Windows 平台深度绑定，欢迎按需改造

## 许可

[MIT License](LICENSE) © 2026 gaodx

> 想了解这个项目是怎么做出来的（含逆向方法与踩过的坑），见 [`docs/项目介绍.md`](docs/项目介绍.md)；
> 发版说明模板见 [`docs/RELEASE.md`](docs/RELEASE.md)。