# find_com_holder.ps1
# 作用：查出「某个 COM 口到底被哪个进程占着」（对应 pyserial 的 PermissionError 13 拒绝访问）
# 用法（管理员或普通用户均可）：
#   pwsh -File find_com_holder.ps1 -Com COM3
# 原理：注册表 HKLM\HARDWARE\DEVICEMAP\SERIALCOMM 把 COM3 映射到设备名 \Device\USBSER000，
#       再用 NtQuerySystemInformation 枚举全系统句柄，找出持有该设备对象的进程。

param(
    [string]$Com = 'COM3'
)

$ErrorActionPreference = 'Stop'

# ── 1. COM 名 -> 内核设备名 ───────────────────────────────────────
$map = Get-ItemProperty 'HKLM:\HARDWARE\DEVICEMAP\SERIALCOMM' -ErrorAction SilentlyContinue
$dev = $null
if ($map) {
    foreach ($p in $map.PSObject.Properties) {
        if ($p.Name -notlike 'PS*' -and $p.Value -eq $Com) { $dev = $p.Name }
    }
}
if (-not $dev) { Write-Output "$Com 当前不在系统串口表里（设备没插上或被禁用）"; return }
Write-Output "$Com -> $dev"

# ── 2. 句柄枚举 ───────────────────────────────────────────────────
$src = @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Threading;

public class HScan
{
    [DllImport("ntdll.dll")]
    static extern int NtQuerySystemInformation(int cls, IntPtr buf, int len, out int ret);
    [DllImport("ntdll.dll")]
    static extern int NtQueryObject(IntPtr h, int cls, IntPtr buf, int len, out int ret);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern IntPtr OpenProcess(uint access, bool inherit, int pid);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool DuplicateHandle(IntPtr src, IntPtr hs, IntPtr tgt, out IntPtr ht, uint access, bool inherit, uint opts);
    [DllImport("kernel32.dll")]
    static extern IntPtr GetCurrentProcess();
    [DllImport("kernel32.dll")]
    static extern bool CloseHandle(IntPtr h);

    const int SystemExtendedHandleInformation = 64;
    const uint PROCESS_DUP_HANDLE = 0x0040;
    const uint DUPLICATE_SAME_ACCESS = 0x0002;

    [StructLayout(LayoutKind.Sequential)]
    struct Entry
    {
        public IntPtr Object;
        public IntPtr Pid;
        public IntPtr Handle;
        public uint GrantedAccess;
        public ushort CreatorBackTraceIndex;
        public ushort ObjectTypeIndex;
        public uint HandleAttributes;
        public uint Reserved;
    }

    static string ReadUnicodeString(IntPtr buf)
    {
        short len = Marshal.ReadInt16(buf, 0);
        if (len <= 0) return "";
        IntPtr p = Marshal.ReadIntPtr(buf, 8);
        if (p == IntPtr.Zero) return "";
        return Marshal.PtrToStringUni(p, len / 2);
    }

    static string QueryStr(IntPtr h, int cls, int timeoutMs)
    {
        string result = null;
        Thread th = new Thread(delegate ()
        {
            IntPtr buf = Marshal.AllocHGlobal(8192);
            try
            {
                int need;
                int st = NtQueryObject(h, cls, buf, 8192, out need);
                if (st == 0) result = ReadUnicodeString(buf);
            }
            catch { }
            finally { Marshal.FreeHGlobal(buf); }
        });
        th.IsBackground = true;
        th.Start();
        if (!th.Join(timeoutMs)) return "";
        return result;
    }

    public static List<string> Scan(string match)
    {
        var outp = new List<string>();
        int need = 0;
        NtQuerySystemInformation(SystemExtendedHandleInformation, IntPtr.Zero, 0, out need);
        int size = need > 0 ? need + 1024 * 1024 : 32 * 1024 * 1024;
        IntPtr buf = IntPtr.Zero;
        int st = unchecked((int)0xC0000004);
        for (int attempt = 0; attempt < 6; attempt++)
        {
            if (buf != IntPtr.Zero) Marshal.FreeHGlobal(buf);
            buf = Marshal.AllocHGlobal(size);
            int ret;
            st = NtQuerySystemInformation(SystemExtendedHandleInformation, buf, size, out ret);
            if (st == 0) break;
            if (unchecked((uint)st) != 0xC0000004u) break;
            size = ret + 1024 * 1024;
        }
        try
        {
            if (st != 0) { outp.Add("ERR snapshot 0x" + st.ToString("X")); return outp; }

            long count = (long)Marshal.ReadIntPtr(buf, 0);
            IntPtr cur = GetCurrentProcess();
            int entrySize = Marshal.SizeOf(typeof(Entry));
            int header = IntPtr.Size * 2;

            var procs = new Dictionary<IntPtr, IntPtr>();
            var types = new Dictionary<ushort, string>();

            for (long i = 0; i < count; i++)
            {
                IntPtr p = new IntPtr(buf.ToInt64() + header + i * entrySize);
                Entry e = (Entry)Marshal.PtrToStructure(p, typeof(Entry));
                if (e.Pid == IntPtr.Zero) continue;
                int pid = e.Pid.ToInt32();
                if (pid == 0 || pid == 4) continue;

                IntPtr hproc;
                if (!procs.TryGetValue(e.Pid, out hproc))
                {
                    hproc = OpenProcess(PROCESS_DUP_HANDLE, false, pid);
                    procs[e.Pid] = hproc;
                }
                if (hproc == IntPtr.Zero) continue;

                IntPtr dup;
                if (!DuplicateHandle(hproc, e.Handle, cur, out dup, 0, false, DUPLICATE_SAME_ACCESS)) continue;

                try
                {
                    string tname;
                    if (!types.TryGetValue(e.ObjectTypeIndex, out tname))
                    {
                        tname = QueryStr(dup, 2, 300);
                        types[e.ObjectTypeIndex] = tname;
                    }
                    if (tname != "File") continue;

                    string nm = QueryStr(dup, 1, 300);
                    if (string.IsNullOrEmpty(nm)) continue;
                    if (nm.IndexOf(match, StringComparison.OrdinalIgnoreCase) >= 0)
                        outp.Add(pid + "|" + e.Handle.ToInt64().ToString("X") + "|" + nm);
                }
                finally { CloseHandle(dup); }
            }
        }
        finally { Marshal.FreeHGlobal(buf); }
        return outp;
    }
}
'@

if (-not ('HScan' -as [type])) { Add-Type -TypeDefinition $src -Language CSharp }

$hits = [HScan]::Scan($dev)
if ($hits.Count -eq 0) {
    Write-Output "没有任何进程持有 $dev 的句柄（端口空闲，可以打开）"
    return
}
foreach ($line in $hits) {
    $parts = $line -split '\|'
    if ($parts[0] -eq 'ERR') { Write-Output $line; continue }
    $procName = try { (Get-Process -Id ([int]$parts[0]) -ErrorAction Stop).ProcessName } catch { '?' }
    $path = try { (Get-Process -Id ([int]$parts[0]) -ErrorAction Stop).Path } catch { '' }
    Write-Output ("占用者: PID={0} ({1})  Handle=0x{2}  {3}" -f $parts[0], $procName, $parts[1], $path)
}
Write-Output "解除占用：Stop-Process -Id <PID>  /  或拔插 USB 让设备重枚举"
