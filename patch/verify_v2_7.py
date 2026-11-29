#!/usr/bin/env python3
"""Audit KeiMi 2.7.x for its native persistent status-bar clock metrics path.

Read-only DEX auditor. It intentionally does not inject a second TextView
hook: 2.7.x already carries its own status-clock runtime.
Usage: python3 patch/verify_v2_7.py path/to/KeiMi.apk
"""
from __future__ import annotations
import argparse
import struct
import zipfile
from pathlib import Path


class DexError(Exception):
    pass


class Dex:
    def __init__(self, data: bytes):
        self.d = data
        if not data.startswith(b"dex\n") or len(data) < 0x70:
            raise DexError("不是有效的 DEX 文件")

        def u32(o: int) -> int:
            return struct.unpack_from("<I", data, o)[0]

        self.u32 = u32
        self.strings = []
        n, off = u32(0x38), u32(0x3c)
        for i in range(n):
            p = u32(off + i * 4)
            _, p = self.uleb(p)
            end = data.find(b"\0", p)
            if end < 0:
                raise DexError("DEX 字符串表损坏")
            self.strings.append(data[p:end].decode("utf-8", "replace"))

        n, off = u32(0x40), u32(0x44)
        self.types = [self.strings[u32(off + i * 4)] for i in range(n)]
        n, off = u32(0x48), u32(0x4c)
        self.protos = []
        for i in range(n):
            _, ret, params = struct.unpack_from("<III", data, off + i * 12)
            args = []
            if params:
                size = u32(params)
                args = [
                    self.types[struct.unpack_from("<H", data, params + 4 + j * 2)[0]]
                    for j in range(size)
                ]
            self.protos.append((self.types[ret], tuple(args)))

        n, off = u32(0x58), u32(0x5c)
        self.methods = []
        for i in range(n):
            c, proto, name = struct.unpack_from("<HHI", data, off + i * 8)
            self.methods.append((self.types[c], self.protos[proto], self.strings[name]))

        n, off = u32(0x60), u32(0x64)
        self.classes = {}
        for i in range(n):
            c, _, _, _, _, _, class_data, _ = struct.unpack_from(
                "<IIIIIIII", data, off + i * 32
            )
            desc = self.types[c]
            methods = []
            if class_data:
                p = class_data
                static_count, p = self.uleb(p)
                instance_count, p = self.uleb(p)
                direct_count, p = self.uleb(p)
                virtual_count, p = self.uleb(p)
                for count in (static_count, instance_count):
                    for _ in range(count):
                        _, p = self.uleb(p)
                        _, p = self.uleb(p)
                for count in (direct_count, virtual_count):
                    idx = 0
                    for _ in range(count):
                        diff, p = self.uleb(p)
                        idx += diff
                        _, p = self.uleb(p)
                        code_off, p = self.uleb(p)
                        methods.append((self.methods[idx], code_off))
            self.classes[desc] = methods

    def uleb(self, offset: int):
        value = shift = 0
        while True:
            if offset >= len(self.d):
                raise DexError("ULEB128 越界")
            b = self.d[offset]
            offset += 1
            value |= (b & 0x7f) << shift
            if b < 0x80:
                return value, offset
            shift += 7
            if shift > 35:
                raise DexError("ULEB128 非法")

    def method(self, owner: str, name: str):
        return next(
            (code for method, code in self.classes.get(owner, [])
             if method[2] == name),
            None,
        )

    def code_refs(self, code_off: int):
        if not code_off:
            return set(), set()
        units_n = self.u32(code_off + 12)
        u = [
            struct.unpack_from("<H", self.d, code_off + 16 + i * 2)[0]
            for i in range(units_n)
        ]
        widths = {
            2: 2, 3: 3, 5: 2, 6: 3, 8: 2, 9: 3,
            0x13: 2, 0x14: 3, 0x15: 2, 0x16: 2, 0x17: 3,
            0x18: 5, 0x19: 2, 0x1a: 2, 0x1b: 3, 0x1c: 2,
            0x1f: 2, 0x20: 2, 0x22: 2, 0x23: 2, 0x24: 3,
            0x25: 3, 0x26: 3, 0x29: 2, 0x2a: 3, 0x2b: 3, 0x2c: 3,
        }
        for op in range(0x32, 0x3e):
            widths[op] = 2
        for op in range(0x44, 0x6e):
            widths[op] = 2
        for op in range(0x6e, 0x73):
            widths[op] = 3
        for op in range(0x74, 0x79):
            widths[op] = 3
        for op in range(0x90, 0xb0):
            widths[op] = 2
        for op in range(0xd0, 0xe3):
            widths[op] = 2
        for op in range(0xfa, 0x100):
            widths[op] = 3

        methods, strings = set(), set()
        pc = 0
        while pc < len(u):
            x = u[pc]
            op, hi = x & 0xff, x >> 8
            width = widths.get(op, 1)
            if op == 0 and hi in (1, 2, 3) and pc + 1 < len(u):
                width = {
                    1: lambda: 4 + u[pc + 1] // 2,
                    2: lambda: 2 + u[pc + 1] * 4,
                    3: lambda: 4 + u[pc + 1] * 2,
                }[hi]()
            width = max(1, min(width, len(u) - pc))
            if op == 0x1a and width >= 2 and u[pc + 1] < len(self.strings):
                strings.add(self.strings[u[pc + 1]])
            elif op == 0x1b and width >= 3:
                idx = u[pc + 1] | (u[pc + 2] << 16)
                if idx < len(self.strings):
                    strings.add(self.strings[idx])
            elif op in (0x6e, 0x6f, 0x70, 0x71, 0x72,
                        0x74, 0x75, 0x76, 0x77, 0x78, 0xfa, 0xfb) and width >= 3:
                idx = u[pc + 1]
                if idx < len(self.methods):
                    methods.add(self.methods[idx])
            pc += width
        return methods, strings


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("apk", type=Path)
    args = ap.parse_args()
    with zipfile.ZipFile(args.apk) as z:
        dex_names = sorted(
            n for n in z.namelist()
            if n.startswith("classes") and n.endswith(".dex")
        )
        if not dex_names:
            raise SystemExit("APK 中没有 classes*.dex")
        dex = Dex(z.read(dex_names[0]))

    strings = set(dex.strings)
    required = {
        "status_bar_clock_show_power",
        "status_bar_clock_show_temperature",
        "status_bar_clock_refresh_seconds",
        "status_bar_clock_show_seconds",
        "status_bar_clock_hide_units",
        "status_bar_clock_metrics_enabled",
        "KeiMi-StatusClockBattery",
        "android.intent.action.BATTERY_CHANGED",
    }
    results = []
    missing = sorted(required - strings)
    results.append((
        "配置项与运行时标识", not missing,
        "已找到功耗、温度、刷新间隔、显示秒钟/隐藏单位、总开关及线程/广播标识"
        if not missing else "缺少：" + ", ".join(missing),
    ))

    def refs(owner, name):
        code = dex.method(owner, name)
        return dex.code_refs(code) if code else (set(), set())

    br, brs = refs("Lb15;", "run")
    results.append((
        "电池变化广播",
        "android.intent.action.BATTERY_CHANGED" in brs
        and any(m[0] == "Landroid/content/Context;" and m[2] == "registerReceiver" for m in br)
        and any(m[0] == "Lz05;" and m[2] == "l" for m in br)
        and any(m[0] == "Landroid/os/Handler;" and m[2] == "post" for m in br),
        "Lb15.run() 注册电池广播、解析快照并投递后台 Handler",
    ))
    thread, thread_s = refs("Le15;", "o1")
    results.append((
        "后台刷新线程",
        "KeiMi-StatusClockBattery" in thread_s
        and any(m[0] == "Ljava/lang/Thread;" and m[2] == "start" for m in thread),
        "Le15.o1() 创建并启动专用 HandlerThread",
    ))
    stop, _ = refs("Le15;", "oI")
    results.append((
        "刷新任务清理",
        any(m[0] == "Landroid/os/Handler;" and m[2] == "removeCallbacksAndMessages" for m in stop)
        and any(m[0] == "Landroid/os/HandlerThread;" and m[2] == "quitSafely" for m in stop),
        "Le15.oI() 清理 Handler 回调并安全退出线程",
    ))
    hook, _ = refs("Ld15;", "intercept")
    results.append((
        "时钟写入拦截与定时刷新",
        any(m[0] == "Le15;" and m[2] == "I" for m in hook)
        and any(m[0] == "Landroid/os/Handler;" and m[2] == "postAtTime" for m in hook),
        "Ld15.intercept() 触发 TextView 重绘并安排下一次刷新",
    ))
    tick, _ = refs("Lc15;", "I")
    results.append((
        "定时回调生命周期",
        any(m[0] == "Landroid/os/Handler;" and m[2] == "removeCallbacks" for m in tick)
        and any(m[0] == "Le15;" and m[2] == "I" for m in tick),
        "Lc15.I() 清理旧回调并触发下一轮刷新",
    ))
    render, _ = refs("Le15;", "l")
    results.append((
        "功耗/温度文本合成",
        any(m[0] == "Lz05;" and m[2] == "o" for m in render),
        "Le15.l() 调用格式化逻辑组合时钟、功率与温度",
    ))

    print(f"KeiMi DEX audit: {args.apk.name}")
    for name, ok, detail in results:
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
    failed = [name for name, ok, _ in results if not ok]
    if failed:
        print("\n审计未全部通过；不要将旧版补丁直接应用到此 APK。")
        return 2
    print("\n结论：2.7.0 已包含等效的常驻刷新链路。重复注入旧版 TextView Hook 可能造成双重回调/递归 setText，因此本次不再叠加第二套 Hook。")
    print("设置建议：开启功耗与温度显示；刷新间隔可选 1/2/3 秒，2 秒可作为响应和调度频率的折中起点。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
