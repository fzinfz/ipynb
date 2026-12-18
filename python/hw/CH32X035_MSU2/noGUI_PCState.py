# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "psutil>=7.2.2",
#     "pyserial>=3.5",
# ]
# ///

# -*- coding: UTF-8 -*-
"""
MSU2 Mini Monitor - PC State Only (no GUI)
仅保留 show_PC_state() 功能，去除 GUI 和其他显示模式
开机运行并隐藏窗口：taskschd.msc -> 创建任务 -> 常规 -> 隐藏 + "Run whether user is logged on or not" + "No not store password"
"""

import sys
import time
import serial
import serial.tools.list_ports
import psutil


# ══════════════════════════════════════════════════════════════
# ★ LCD 显示方向 — 0 = 正向，1 = 上下翻转
LCD_DIRECTION = 1
# ══════════════════════════════════════════════════════════════

# ══════════════════════════════════════════════════════════════
# ★ 网速单位切换 — 修改此处即可，"Mb" 或 "KB"
NET_UNIT = "Mb"   # "Mb" = Mb/s（最大999）  |  "KB" = KB/s（最大999）
# ══════════════════════════════════════════════════════════════

# ── Flash 页地址常量（与原固件保持一致）──────────────────────────
PHOTO_ADD_PC = 4038   # PC状态背景图 FlashPage
NUM_ADD      = 4026   # 数字字体 FlashPage

# ── RGB565 颜色常量 ────────────────────────────────────────────
RED    = 0xF800
GREEN  = 0x07E0
BLUE   = 0x001F
WHITE  = 0xFFFF
BLACK  = 0x0000
YELLOW = 0xFFE0

# ── 全局串口对象 ───────────────────────────────────────────────
ser = None
Device_State = 0      # 0=未连接, 1=已连接

# 连续"打不开串口"的次数上限：超过就认为句柄已卡死在自己进程里，退出等重启
MAX_OPEN_FAIL = 8
_open_fail_count = 0

# ═══════════════════════════════════════════════════════════════
# 串口读写
# ═══════════════════════════════════════════════════════════════

def close_serial() -> None:
    """
    可靠关闭串口，杜绝"自己锁死 COM 口"。

    背景：设备突然掉线（USB 重枚举 / 供电抖动 / 板子复位）时，pyserial 的
    Serial.close() 内部第一步就是 SetCommTimeouts()，设备已不在时这一步会抛异常，
    于是后面的 CloseHandle() 根本执行不到 —— 句柄泄漏，is_open 还是 True。
    此后本进程再打开同一个 COM 口就是 PermissionError(13, '拒绝访问。')，
    只有拔插 USB 或结束进程才能恢复。

    所以这里不走 close() 单条路：先取消挂起的重叠 IO，再 close()，最后直接
    用 Win32 CloseHandle() 兜底释放 _port_handle。
    """
    global ser
    s, ser = ser, None
    if s is None:
        return

    for fn in ("cancel_read", "cancel_write"):
        try:
            getattr(s, fn)()
        except Exception:
            pass

    try:
        s.close()
    except Exception as e:
        print(f"[串口关闭异常] {e}")

    # 兜底：close() 中途失败时 _port_handle 仍然有效，直接关掉
    h = getattr(s, "_port_handle", None)
    if h:
        try:
            from serial import win32
            win32.CloseHandle(h)
        except Exception:
            pass
        try:
            s._port_handle = None
        except Exception:
            pass

    try:
        s.is_open = False
    except Exception:
        pass


def SER_Write(data: bytes | bytearray) -> None:
    global Device_State
    s = ser
    if s is None or not s.is_open:
        Device_State = 0
        return
    try:
        s.write(data)
    except Exception as e:
        print(f"[串口写入异常] {e}")
        Device_State = 0
        close_serial()


def SER_Read() -> bytes:
    global Device_State
    s = ser
    if s is None or not s.is_open:
        return b""
    try:
        return s.read(s.in_waiting)
    except Exception as e:
        print(f"[串口读取异常] {e}")
        Device_State = 0
        close_serial()
        return b""


# ═══════════════════════════════════════════════════════════════
# LCD 基础指令
# ═══════════════════════════════════════════════════════════════

def LCD_Set_XY(x: int, y: int) -> None:
    cmd = (
        int(2).to_bytes(1, "little") +
        int(0).to_bytes(1, "little") +
        int(x // 256).to_bytes(1, "little") +
        int(x % 256).to_bytes(1, "little") +
        int(y // 256).to_bytes(1, "little") +
        int(y % 256).to_bytes(1, "little")
    )
    SER_Write(cmd)


def LCD_Set_Size(w: int, h: int) -> None:
    cmd = (
        int(2).to_bytes(1, "little") +
        int(1).to_bytes(1, "little") +
        int(w // 256).to_bytes(1, "little") +
        int(w % 256).to_bytes(1, "little") +
        int(h // 256).to_bytes(1, "little") +
        int(h % 256).to_bytes(1, "little")
    )
    SER_Write(cmd)


def LCD_Set_Color(fc: int, bc: int) -> None:
    cmd = (
        int(2).to_bytes(1, "little") +
        int(2).to_bytes(1, "little") +
        int(fc // 256).to_bytes(1, "little") +
        int(fc % 256).to_bytes(1, "little") +
        int(bc // 256).to_bytes(1, "little") +
        int(bc % 256).to_bytes(1, "little")
    )
    SER_Write(cmd)


def LCD_State(direction: int) -> None:
    """
    配置 LCD 显示方向。
    direction=0 → 正向；direction=1 → 上下翻转（与原版 LCD_Change_use 逻辑一致）
    固件指令：[2, 3, 10, direction, 0, 0]
    """
    global Device_State
    cmd = (
        int(2).to_bytes(1, "little") +
        int(3).to_bytes(1, "little") +
        int(10).to_bytes(1, "little") +
        int(direction).to_bytes(1, "little") +
        int(0).to_bytes(1, "little") +
        int(0).to_bytes(1, "little")
    )
    SER_Write(cmd)
    while True:
        time.sleep(0.001)
        recv = SER_Read()
        if not recv:
            return
        if len(recv):
            if recv[0] != cmd[0] or recv[1] != cmd[1]:
                Device_State = 0
            break


def LCD_Photo_wb(x: int, y: int, w: int, h: int,
                 page: int, fc: int, bc: int) -> None:
    """显示单色图片（白底黑字风格，带前景色/背景色）"""
    global Device_State
    LCD_Set_XY(x, y)
    LCD_Set_Size(w, h)
    LCD_Set_Color(fc, bc)
    cmd = (
        int(2).to_bytes(1, "little") +
        int(3).to_bytes(1, "little") +
        int(1).to_bytes(1, "little") +          # 显示单色图片
        int(page // 256).to_bytes(1, "little") +
        int(page % 256).to_bytes(1, "little") +
        int(0).to_bytes(1, "little")
    )
    SER_Write(cmd)
    # 等待回应
    while True:
        time.sleep(0.001)
        recv = SER_Read()
        if not recv:
            return
        if len(recv):
            if recv[0] != cmd[0] or recv[1] != cmd[1]:
                Device_State = 0
            break


def LCD_Color_set(x: int, y: int, w: int, h: int, color: int) -> None:
    """对指定矩形区域进行纯色填充"""
    global Device_State
    LCD_Set_XY(x, y)
    LCD_Set_Size(w, h)
    cmd = (
        int(2).to_bytes(1, "little") +
        int(3).to_bytes(1, "little") +
        int(11).to_bytes(1, "little") +
        int(color // 256).to_bytes(1, "little") +
        int(color % 256).to_bytes(1, "little") +
        int(0).to_bytes(1, "little")
    )
    SER_Write(cmd)
    while True:
        time.sleep(0.001)
        recv = SER_Read()
        if not recv:
            return
        if len(recv):
            if recv[0] != cmd[0] or recv[1] != cmd[1]:
                Device_State = 0
            break


def _draw_label_up(ox: int, oy: int, fc: int, bc: int) -> None:
    """
    在 (ox, oy) 处用 2px 色块像素画「^^」(约 22×9 px)
    布局（S=笔划点，每格 2×2px）：
      ^  ^
     /\\  /\\
    笔划序列（相对 ox,oy）：
      左^: (2,6)(0,4)(2,2) 上升 + (4,4)(2,2) 下降  ← 用斜线段近似
      右^: 偏移 +12
    """
    LCD_Color_set(ox, oy, 24, 9, bc)          # 先清底
    P = 2                                       # 笔划宽度
    # 左 ^ : 两条斜边各3段
    for i in range(3):                          # /  (左上升沿)
        LCD_Color_set(ox + 0 + i*2, oy + 6 - i*2, P, P, fc)
    for i in range(3):                          # \  (右下降沿)
        LCD_Color_set(ox + 4 + i*2, oy + 2 + i*2, P, P, fc)
    # 右 ^ : 同形，x 偏移 +12
    for i in range(3):
        LCD_Color_set(ox + 12 + i*2, oy + 6 - i*2, P, P, fc)
    for i in range(3):
        LCD_Color_set(ox + 16 + i*2, oy + 2 + i*2, P, P, fc)


def _draw_label_dn(ox: int, oy: int, fc: int, bc: int) -> None:
    """
    在 (ox, oy) 处用 2px 色块像素画「\\/」(约 22×9 px)
    布局：
      \\  /
       \\/
    """
    LCD_Color_set(ox, oy, 24, 9, bc)
    P = 2
    # \ 左下降沿（3段）
    for i in range(4):
        LCD_Color_set(ox + 0 + i*2, oy + 0 + i*2, P, P, fc)
    # / 右上升沿（3段）
    for i in range(4):
        LCD_Color_set(ox + 14 + i*2, oy + 6 - i*2, P, P, fc)


# ═══════════════════════════════════════════════════════════════
# show_PC_state() — 核心显示逻辑
# ═══════════════════════════════════════════════════════════════

_first_call      = True   # 首次调用标志（重连后重置）
_net_tx_last     = 0      # 上次采样：已发送字节数
_net_rx_last     = 0      # 上次采样：已接收字节数
_net_time_last   = 0.0    # 上次采样时间戳


def _calc_speed(delta_bytes: int, dt: float) -> int:
    """
    根据 NET_UNIT 将字节差值转为显示整数，统一钳位 0-999（三位显示）。
    MB → Mb/s（× 8 ÷ 1024²，最大 999）
    KB → KB/s（÷ 1024， 最大 999）
    """
    if dt <= 0:
        return 0
    if NET_UNIT == "KB":
        val = int(delta_bytes / dt / 1024)
    else:  # Mb → Mb/s
        val = int(delta_bytes * 8 / dt / (1024 * 1024))
    return max(0, min(val, 999))


def show_PC_state(fc: int = BLUE, bc: int = BLACK) -> None:
    """
    LCD 四格显示：
      左上 CPU%  │  右上 RAM%
      左下 TX    │  右下 RX
    TX/RX 单位由顶部 NET_UNIT 控制（"MB" 或 "KB"）。
    """
    global _first_call, _net_tx_last, _net_rx_last, _net_time_last

    if _first_call:
        _first_call = False
        nio = psutil.net_io_counters()
        _net_tx_last   = nio.bytes_sent
        _net_rx_last   = nio.bytes_recv
        _net_time_last = time.time()
        LCD_State(LCD_DIRECTION)                             # 设置显示方向
        LCD_Photo_wb(0, 0, 160, 80, PHOTO_ADD_PC, fc, bc)   # 背景

        # 覆写标签区（y=33~46，两行数字之间的14px分隔区）
        # 左下「磁盘」→「^^」，右下「电池」→「\/」
        _draw_label_up(1,  35, fc, bc)   # ^^ 居中于左下标签区
        _draw_label_dn(81, 35, fc, bc)   # \/ 居中于右下标签区

    # ── 读取系统数据 ───────────────────────────────────────────
    CPU = int(psutil.cpu_percent(interval=0.5))
    RAM = int(psutil.virtual_memory().percent)
    DISK = int(psutil.disk_usage('/').used*100/psutil.disk_usage('/').total)
    battery = psutil.sensors_battery()   
    BAT = int(battery.percent) if battery else 100

    # 网速采样（上传 TX + 下载 RX）
    now  = time.time()
    nio  = psutil.net_io_counters()
    dt   = now - _net_time_last
    tx   = _calc_speed(nio.bytes_sent - _net_tx_last, dt)
    rx   = _calc_speed(nio.bytes_recv - _net_rx_last, dt)
    _net_tx_last   = nio.bytes_sent
    _net_rx_last   = nio.bytes_recv
    _net_time_last = now

    unit = "Mb/s" if NET_UNIT == "Mb" else "KB/s"
    print(f"CPU={CPU:3d}%  RAM={RAM:3d}%  DISK={DISK:3d}%  BAT={BAT:3d}%  "
          f"TX={tx:3d}{unit}  RX={rx:3d}{unit}")

    # ── 辅助显示函数 ───────────────────────────────────────────
    def show_2digit(x_tens: int, y: int, value: int) -> None:
        LCD_Photo_wb(x_tens,      y, 24, 33, (value // 10) + NUM_ADD, fc, bc)
        LCD_Photo_wb(x_tens + 24, y, 24, 33, (value % 10)  + NUM_ADD, fc, bc)

    def show_3digit(x_start: int, y: int, value: int, color: int = fc) -> None:
        """显示三位数（百位+十位+个位），每位 24px 宽，color 默认同前景色"""
        LCD_Photo_wb(x_start,      y, 24, 33, (value // 100)       + NUM_ADD, color, bc)
        LCD_Photo_wb(x_start + 24, y, 24, 33, ((value // 10) % 10) + NUM_ADD, color, bc)
        LCD_Photo_wb(x_start + 48, y, 24, 33, (value % 10)         + NUM_ADD, color, bc)

    def show_overflow_bit(x: int, y: int, overflow: bool) -> None:
        """overflow=True → 显示'1'百位前缀，否则空白"""
        page = 10 + NUM_ADD if overflow else 11 + NUM_ADD
        LCD_Photo_wb(x, y, 8, 33, page, fc, bc)

    # ── CPU（左上角，y=0）──────────────────────────────────────
    show_overflow_bit(24, 0, CPU >= 100)
    show_2digit(32, 0, CPU % 100)

    # ── RAM（右上角，y=0）──────────────────────────────────────
    show_overflow_bit(104, 0, RAM >= 100)
    show_2digit(112, 0, RAM % 100)

    # ── TX 上传网速（左下角，y=47，三位显示，x=4 起）───────────
    show_3digit(4, 47, tx, GREEN)

    # ── RX 下载网速（右下角，y=47，三位显示，x=84 起，黄色）──────
    show_3digit(84, 47, rx, YELLOW)


# ═══════════════════════════════════════════════════════════════
# 设备连接
# ═══════════════════════════════════════════════════════════════

class MSN_Device:
    def __init__(self, com, version):
        self.com      = com
        self.version  = version
        self.baud_rate = 19200


def connect_device() -> bool:
    """扫描串口并尝试连接 MSN 设备，成功返回 True。"""
    global ser, Device_State, _open_fail_count

    close_serial()          # 先清掉上一轮可能残留的句柄，别自己锁自己

    port_list = list(serial.tools.list_ports.comports())
    if not port_list:
        print("未检测到串口，请确保设备已连接")
        return False

    for port_info in port_list:
        try:
            ser = serial.Serial(port_info.name, 19200, timeout=2)
        except PermissionError as e:
            _open_fail_count += 1
            print(f"{port_info.name} 无法打开（被占用）: {e}  [{_open_fail_count}/{MAX_OPEN_FAIL}]")
            if _open_fail_count >= MAX_OPEN_FAIL:
                print("串口连续多次打不开，本进程大概率已把句柄卡死在自己的句柄表里；"
                      "退出让计划任务重启进程（拔插 USB 也能立刻解开）")
                raise SystemExit(3)
            continue
        except Exception as e:
            print(f"{port_info.name} 无法打开: {e}")
            continue

        # 设备可能刚上电/刚被重枚举，给它 2 秒把 "\\0MSNxx" 握手串吐出来再判断，
        # 只等 250ms 容易误判成"不是目标设备"而反复开关串口（还会不断翻转 DTR）。
        recv = b""
        deadline = time.time() + 2.0
        while time.time() < deadline and len(recv) < 6:
            chunk = SER_Read()
            if chunk:
                recv += chunk
            else:
                time.sleep(0.05)

        if not recv:
            close_serial()
            continue

        try:
            text = recv.decode("gbk", errors="ignore")
        except Exception:
            close_serial()
            continue

        # 在接收到的数据中查找 MSN 设备标识
        for n in range(len(text) - 5):
            if (ord(text[n]) == 0 and
                    text[n+1:n+4] == "MSN" and
                    text[n+4].isdigit() and
                    text[n+5].isdigit()):
                # 发送确认握手
                handshake = b"\x00MSNCN"
                SER_Write(handshake)
                time.sleep(0.25)
                resp = SER_Read()
                try:
                    resp_str = resp.decode("gbk", errors="ignore")
                    if (ord(resp_str[0]) == 0 and
                            resp_str[1:6] == "MSNCN"):
                        print(f"MSN 设备连接成功: {port_info.name}")
                        Device_State = 1
                        _open_fail_count = 0
                        return True
                except Exception:
                    pass
                print(f"{port_info.name}: 握手失败")
                break

        close_serial()

    print("未找到可用的 MSN 设备")
    return False


# ═══════════════════════════════════════════════════════════════
# 主循环
# ═══════════════════════════════════════════════════════════════

def main() -> None:
    global Device_State, _first_call, _net_tx_last, _net_rx_last, _net_time_last

    print("MSU2 Mini Monitor — PC State mode")
    print(f"CPU: {psutil.cpu_count(logical=False)} 核 / {psutil.cpu_count()} 逻辑  "
          f"{round(psutil.cpu_freq().current / 1000, 1)} GHz")
    mem = psutil.virtual_memory()
    print(f"RAM: {round(mem.total / (1024**3))} GB  当前占用 {mem.percent}%")
    print("按 Ctrl+C 退出\n")

    try:
        while True:
            if Device_State == 0:
                print("正在扫描设备...")
                if not connect_device():
                    time.sleep(2)
                    continue
                _first_call = True   # 重连后强制重绘背景

            # 持续刷新 PC 状态
            show_PC_state(fc=BLUE, bc=BLACK)

            if Device_State == 0:   # 刷新期间掉线
                print("设备断开，尝试重连...")

    except KeyboardInterrupt:
        print("\n用户中断，退出。")
    finally:
        close_serial()


if __name__ == "__main__":
    main()
