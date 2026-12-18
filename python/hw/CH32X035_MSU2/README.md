# CH32x035

- 主控：**沁恒 CH32X035**，内置 USB 和 PD PHY，20 KB SRAM / 62 KB CodeFlash [wch.cn](https://www.wch.cn/products/CH32X035.html)
- USB：主控原生 USB 2.0 全速（12 Mbps）设备，没有使用 CH340 或 CH343 这类桥接芯片。

| 层面 | 数值 | 依据 |
| --- | --- | --- |
| MCU 位宽 | **32 位**，青稞 RISC-V4C 内核，RV32IMAC，最高 48 MHz | 芯恒规格书 [PDF](https://wmsc.lcsc.com/wmsc/upload/file/pdf/v2/lcsc/2506051505_WCH-CH32X033F8P6_C19268290.pdf) |
| 串口帧 | **8 数据位 / 无校验 / 1 停止位（8N1）**，19200 bps | `serial.Serial(port, 19200)` 使用 pyserial 默认的 8N1 |
| 显色位深 | **16 bit，RGB565** | 脚本里的 `0xF800 / 0x07E0 / 0x001F` 就是它 |

# taskschd.msc

```bat
install-autostart.bat # need uv
schtasks /delete /tn "MSU2PCState" /f  # undo
```

1. Resolves `noGUI_PCState.py` next to the script and `uv` from `PATH` (full path baked into the task — Task Scheduler `PATH` is minimal).
2. Warms the uv cache (Python + `psutil` / `pyserial`) and checks `--offline` works — S4U tasks have no network, so the logon run must not download packages.
3. Stops any running `noGUI_PCState` instance so the COM port is free.
4. Registers task `MSU2PCState`:
   - Trigger: at logon
   - Action: `uv run --offline <script>`
   - **S4U + Hidden** — matches the note in `noGUI_PCState.py` (“Run whether user is logged on or not” + “Do not store password”), no console, no stored password, no UAC
   - Restart 5× on failure (covers `SystemExit(3)` on a stuck COM handle)
   - Unlimited runtime, allowed on battery
5. Starts the task immediately and checks the process is up.

# bug fix log
## could not open port 'COM3': PermissionError
**结论：不是系统问题，也不是硬件问题，是你的脚本自己把 COM3 句柄漏在手里，然后自己把自己锁死了。**

我枚举了全系统句柄，直接抓到了现场：

```
COM3 -> \Device\USBSER000
占用者: PID=18172 (python)  Handle=0x2DC  ...cpython-3.14...\python.exe
```

同一个进程既持有 `\Device\USBSER000`，又打印 `PermissionError(13, 拒绝访问)` —— 这种“自己占自己”的状态，任何外部程序都打不开，只有两种办法解开：拔插 USB（让设备重新枚举、旧句柄失效），或者杀掉进程。

**失败链条是这样的**

1. 脚本正常连着跑，某个时刻 USB 侧掉了一下（重枚举、供电抖动、板子复位都算）。
2. 下一次 `ser.read()` / `ser.write()` 抛异常 → 进入你写的 `except` 分支 → 调用 `ser.close()`。
3. pyserial 3.5 的 `serialwin32._close()` 第一步就是 `SetCommTimeouts(self._port_handle, ...)`，设备已经不在了，这一步直接抛 `SerialException`，后面的 `CloseHandle(self._port_handle)` **根本没执行到**，`_port_handle` 还挂着、`is_open` 仍是 True —— 句柄泄漏。
4. 你外层又写了 `except Exception: pass`，把这个关闭失败吞掉了，表面看“已关闭”。
5. 于是 `connect_device()` 每 2 秒重试一次，永远 `拒绝访问`，日志就卡在“正在扫描设备…”。
6. 拔插 USB 能恢复，是因为设备对象被销毁、僵尸句柄失效；换硬件没用，是因为新板子重枚举后照样叫 `\Device\USBSER000`（COM3），仍然被那个旧句柄挡着。

**已改的代码**

- 新增 `close_serial()`：先 `cancel_read()/cancel_write()` 取消挂起的重叠 IO，再 `close()`，最后用 `serial.win32.CloseHandle(_port_handle)` 兜底强制释放句柄，彻底堵住第 3 步的漏洞。`SER_Write` / `SER_Read` / 扫描入口 / `finally` 全部改走它。
- 连续 `PermissionError` 8 次（约 20 秒）就 `raise SystemExit(3)`，配合你的计划任务“失败时重新启动”，进程一换新句柄表就自愈，不用再拔线。
- 握手窗口从 `sleep(0.25)` + 一次读，改成 2 秒内持续累积数据再判定：设备刚上电时要一会儿才吐 `\0MSNxx`，原来那 250 ms 容易误判，判失败就关串口重开，还会顺带反复翻转 DTR。
- `connect_device()` 入口先 `close_serial()`，避免上一轮的残留对象干扰。

**以后掉线时自检一条命令**

```powershell
pwsh -File D:\elec\PC-Mini-Monitor-RiscV\py\tools\find_com_holder.ps1 -Com COM3
```

看到占用者是你自己的 python，就说明是老毛病复发了（重启进程即可）；看到是别的程序，那就是真被抢占了。

另外补一句：你这块是 WCH 的桥接芯片（`VID_1A86&PID_FE0C`），走的是微软 `usbser.sys`