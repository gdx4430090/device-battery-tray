# -*- coding: utf-8 -*-
"""设备识别与 HID 集合用途映射。

口径来自本机 PnP 枚举（见《外设HID设备清单》）。
usage_page / usage 依据 HID Usage Tables 标准推断，未逐字节验证；
私有通道归属以实际抓包为准。
"""

# 已知物理外设：(vid, pid) -> 显示信息
# 注意：贱驴接收器重插后枚举 PID 会在 D028 / D209 之间切换，两个 PID 都纳入匹配；
# 以当次 hidapi/PnP 实测在线为准。
KNOWN_DEVICES = {
    (0x362D, 0xD028): {"name": "贱驴 RSR7 Ultra 鼠标", "kind": "鼠标", "relevant": True},
    (0x362D, 0xD209): {"name": "贱驴 RSR7 Ultra 鼠标", "kind": "鼠标", "relevant": True},
    (0x3837, 0x3033): {"name": "迈从 G75 V2 键盘", "kind": "键盘", "relevant": True},
    (0x3837, 0x2021): {"name": "迈从 G75 V2（8K 链路）", "kind": "键盘", "relevant": True},
    (0x373E, 0x0044): {"name": "Chilkey Glacier LW 8K L（翎翼120）", "kind": "鼠标", "relevant": True},
    (0x373E, 0x0045): {"name": "Chilkey Glacier LW 8K L（翎翼120）", "kind": "鼠标", "relevant": True},
    # 雷柏 RAPOO 2.4G 无线键鼠套装（9600M 类：键盘锂电可充、鼠标干电池）。
    # 摸底（2026-11-26）：私有 Col01（0xFF00:0x000E）可打开，但 feature 无端点、无自发
    # input、output write 盲探均无回应；标准鼠标/键盘集合被系统输入驱动独占（hidapi read error、
    # CreateFile 失败）。官方驱动链接已 404 下架。键盘低电以本体 LED 指示为准；电量帧是否经 HID
    # 上报需官方配置器会话抓帧或内核抓包确认，未打通前不臆造百分比。
    (0x24AE, 0x2013): {"name": "雷柏 RAPOO 2.4G 无线键鼠套装", "kind": "键鼠套装", "relevant": True},
    # 绿联 UGREEN 2.4G 鼠标（接收器复合出键盘/多媒体集合；manuf 显示标准系统设备）。
    (0x2B89, 0x0043): {"name": "绿联 UGREEN 2.4G 鼠标", "kind": "鼠标", "relevant": True},
    # Delux 多彩 2.4G 键盘（manuf=Compx，方案商贴牌；含标准键盘集合）。
    (0x25A7, 0xFA61): {"name": "Delux 多彩 2.4G 键盘", "kind": "键盘", "relevant": True},
    # Delux 多彩 2.4G 鼠标（manuf=Telink 泰凌微方案芯片；仅鼠标集合，无键盘集合）。
    (0x248A, 0x8368): {"name": "Delux 多彩 2.4G 鼠标", "kind": "鼠标", "relevant": True},
    # NuPhy Node 100 LP（serial=NuPhy Keybord 0720）：
    # 19F5:2620 = 无线 2.4G dongle 模式（prod=Node 100 LP Dongle）；私有通道无任何
    #   主动上报/feature 回包/output 盲探无响应，无线链路电量读不到，保持协议待逆向。
    # 19F5:1037 = 有线连接模式（prod=Node 100 LP）；MI_3 0x0001:0x0000 私有命令通道，已打通。
    # 19F5:1020 = Upgrader（固件升级/恢复）模式，UP=0xFF00，协议未打通。
    (0x19F5, 0x2620): {"name": "NuPhy Node 100 LP（2.4G dongle，协议待复核）", "kind": "键盘", "relevant": True},
    (0x19F5, 0x1037): {"name": "NuPhy Node 100 LP", "kind": "键盘", "relevant": True},
    (0x19F5, 0x1020): {"name": "NuPhy Node 100 LP（Upgrader 模式，协议待复核）", "kind": "键盘", "relevant": True},
    (0x19F5, 0x0737): {"name": "NuPhy Node 100 LP（Upgrader 模式，协议待复核）", "kind": "键盘", "relevant": True},
    # imk60 自定制定制键盘（VID 0x1027 / PID 0x0727，manuf=kleenahida1027）：仅有线、无电池，
    # 不做电量读取；卡片固定显示在线与 100%。私有候选 MI_1 0xFF60:0x0061 为厂商命令通道。
    (0x1027, 0x0727): {"name": "imk60 键盘", "kind": "键盘", "relevant": True, "no_battery": True, "wired": True},
}

# 同一物理设备的 PID 别名：枚举到别名 PID 时复用主 PID 的协议定义。
PID_ALIASES = {
    (0x362D, 0xD209): (0x362D, 0xD028),
    # Chilkey 2.4G 链路重枚举后 PID 在 0044 / 0045 间切换，协议完全相同
    (0x373E, 0x0045): (0x373E, 0x0044),
}

# 明确与无线外设电量无关的设备
IRRELEVANT_VID_PID = {
    (0x0B05, 0x19AF): "华硕 AURA 主板/机箱灯控",
    (0x05E3, 0x0610): "USB 集线器",
    (0x05E3, 0x0626): "USB 集线器",
    (0x1A86, 0x8091): "USB 集线器",
}

# 虚拟总线关键字（厂商名 / 产品名 / 设备路径命中即过滤，不计入真实设备）
VIRTUAL_KEYWORDS = ("TENCENT", "MYAPPS")


def is_virtual(entry: dict) -> bool:
    blob = " ".join(
        str(entry.get(k) or "") for k in ("manufacturer_string", "product_string", "path")
    ).upper()
    return any(k in blob for k in VIRTUAL_KEYWORDS)


def classify_usage(usage_page, usage):
    """根据 HID 用途页返回 (用途标签, 通道性质)。

    通道性质：standard=标准 HID 集合；vendor=私有协议候选通道。
    """
    up = usage_page or 0
    u = usage or 0

    if up == 0x01:  # Generic Desktop Page
        if u == 0x02:
            return "标准鼠标（位移/按键/滚轮）", "standard"
        if u == 0x06:
            return "标准键盘（按键输入）", "standard"
        if u == 0x80:
            return "系统控制器（电源/睡眠等）", "standard"
        if u == 0x00:
            # usage=0 的私有命令集合（NuPhY MI_3 0x0001:0x0000 走私有 HID 帧）
            return "供应商自定义命令集合（私有候选）", "vendor"
        return "通用桌面集合", "standard"
    if up == 0x0C:  # Consumer Page
        return "多媒体/功能键（Consumer Control）", "standard"
    if up == 0x8C:  # Bar Code Scanner Page
        return "条形码读取器（厂商复用用途页，疑似私有通道）", "vendor"
    if up >= 0xFF00:  # Vendor-defined Page
        return "供应商定义设备（私有候选）", "vendor"
    return "通用输入集合", "standard"


# --------------------------------------------------------------------------- #
# 已在本机打通收发的私有协议。
# 迈从条目偏移已通过 CDP 挂钩官方驱动页实抓校准：命令 0x05 回包，剥离前 8 字节头后
# funcConfig[32] = 原始电量（原始回包下标 40）。官方卡片按 10 一档四舍五入到整十：
#   0-14→10, 15-24→20, 25-34→30, 35-44→40, 45-54→50, 55-64→60,
#   65-74→70, 75-84→80, 85-94→90, 95-100→100（等价 (raw+5)//10*10）。
# 复测（放电态）：原始 89 → 卡片 90%；应答集合 MI=1，usage_page 0x0001 / usage 0x0000；
# 私有集合 MI=2（0xFF31:0x0074）回包一致。充电状态位待插电样本对照，暂不解析。
# --------------------------------------------------------------------------- #
PROTOCOLS = {
    (0x3837, 0x3033): {
        "label": "迈从 3837:3033 G75V2（已对齐官方读数）",
        # 应答集合：MI=1，usage_page 0x0001 / usage 0x0000
        "collection": (0x0001, 0x0000),
        # output report：00 55 05 00 38 38 + 零填充（共 65 字节，report id 0）
        "request": bytes.fromhex("00 55 05 00 38 38") + bytes(59),
        # 回复头 AA 05；电量字节在原始回包下标 40（=剥离 8 字节头后的偏移 32）
        "header": (0xAA, 0x05),
        "level_byte": 40,
        # MC 位协议：字节最高位=充电标志，低 7 位=电量百分比
        "mc_bits": True,
        "kind": "keyboard",
        # 显示层按官方 10 档表归整，与卡片一致
        "display": "range10",
        "calibrated": True,
    },
    (0x3837, 0x2021): {
        "label": "迈从 3837:2021 G75V2（8K 链路，读数待校准）",
        # 同接收器另一枚举；应答集合与 3033 同为 MI_1 0x0001:0x0000
        "collection": (0x0001, 0x0000),
        "request": bytes.fromhex("00 55 05 00 38 38") + bytes(59),
        "header": (0xAA, 0x05),
        "level_byte": 40,
        "mc_bits": True,
        "kind": "keyboard",
        "display": "range10",
        # 电量字节偏移尚未用官方页面数字复核，先标待校准
        "calibrated": False,
    },
    # Chilkey Glacier LW 8K L（翎翼120）373E:0044 / 0045（2.4G 链路重枚举后 PID 切换，协议相同）。
    # 通道：feature report（MI_2，0xFFFF:0x0000），报告长度 65 字节 = reportId(0) + 64 字节数据。
    # 查询帧 data：data[2]=2, data[3]=2, data[5]=131(0x83)（getBatPer）。
    # 应答分支 B：data[0]=0xA1, data[3]=2, data[5]=131；电量=data[7]，充电标志候选=data[6]。
    # 实测 0044 放电态 data[7]=0x63=99；0045 放电态 data[7]=0x62=98，均与官方页对齐；data[6]=00（放电）。
    # 注意：hidapi get_feature_report 按 64 字节读取会 read error，需用 ctypes HidD_GetFeature(65)。
    # 充电标志位尚未用充电态样本复核，calibrated=False。
    (0x373E, 0x0044): {
        "label": "Chilkey 373E:0044/0045 翎翼120（feature 通道，充电标志待复核）",
        "channel": "feature",
        "collection": (0xFFFF, 0x0000),
        "feature_len": 65,
        # data 64 字节：data[2]=2, data[3]=2, data[5]=131；reportId 字节由 monitor 补 0
        "request_data": bytes([0, 0, 2, 2, 0, 131]) + bytes(58),
        "header": (0xA1, 0x00, 0x02, 0x02),
        "level_byte": 7,
        "charge_byte": 6,
        "kind": "mouse",
        "display": "raw",
        "calibrated": False,
    },
    # 贱驴 RSR7 Ultra（在线 PID 在 362D:D028 / D209 间切换，别名复用本条）。
    # 状态：未校准。早期 D028 枚举曾读到电量下标 20=0x54=84 对齐官方卡片；
    # 当前固件 MI_4 应答帧字节与官方电量对不上，output / feature 写入多失败，
    # 电量上报帧不路由到 hidapi。需在放电 / 充电中 / 已充满三态各抓一帧对照后，
    # 再定准电量字节与充电标志位；calibrated=False，读不到可信值时标“待复核”。
    (0x362D, 0xD028): {
        "label": "贱驴 362D:D028/D209 RSR7 Ultra（当前固件读数待复核）",
        # 私有命令集合：MI_4，usage_page 0xFFC1 / usage 0x0001
        "collection": (0xFFC1, 0x0001),
        # output report：reportId 0xB3(179)，data[0]=0x06，共 33 字节，其余补零
        "request": bytes([0xB3, 0x06]) + bytes(31),
        # 回包首字节 reportId 0xB4(180)，data[0]=0x06；电量字节下标待复核
        "header": (0xB4, 0x06),
        "level_byte": 20,
        "kind": "mouse",
        # 官方卡片直接显示原始百分比，不做 10 档归整
        "display": "raw",
        "calibrated": False,
    },
    # NuPhY Node 100 LP 有线 19F5:1037（MI_3 0x0001:0x0000 私有命令通道）。
    # 协议来自 CDP 挂钩官方 NuPhY IO 网页 WebHID 抓包：出帧头 0x55 / 回帧头 0xAA，
    # 命令码在第 2 字节。电量查询命令 0xA0；应答 AA A0 00 <b> …，电量/状态同处 <b>：
    #   低 7 位（&127）= 电量百分比，最高位（&128）= 充电标志（mc_bits）。
    # 锚点（2026-11-27 有线）：Fn+\ 显示 4/5 格（≈80%），热稳定低 7 位=0x4B=75%（四格区间），对齐。
    # 充电位已双态复核：放电态 b=0x4B（bit7=0），插线充电闪灯态 b=0xCB（bit7=1，低 7 位仍 75）。
    # 冷启动前几帧字节会抖动（0x2F/0xCF），以连续采样稳定值为准。
    # 同批另一命令 0xA1 回包低 7 位 66/88% 非电量（状态类），不要混用。
    (0x19F5, 0x1037): {
        "label": "NuPhY Node 100 LP（有线，电量/充电位已对齐）",
        "collection": (0x0001, 0x0000),
        # output report（reportId 0）：55 A0 00 20 0E 06 06 06 + 零填充，共 65 字节
        "request": bytes.fromhex("00 55 A0 00 20 0E 06 06 06") + bytes(56),
        "header": (0xAA, 0xA0),
        "level_byte": 3,
        "mc_bits": True,
        "kind": "keyboard",
        "display": "raw",
        "calibrated": True,
    },
}


def match_protocol(vid, pid, usage_page, usage):
    """返回该集合匹配到的已验证协议；无则返回 None。

    先按原始 (vid, pid) 查；未命中再走 PID_ALIASES 复用主 PID 协议。
    """
    key = (vid, pid)
    proto = PROTOCOLS.get(key)
    if proto is None:
        proto = PROTOCOLS.get(PID_ALIASES.get(key))
    if proto and (usage_page, usage) == proto["collection"]:
        return proto
    return None
