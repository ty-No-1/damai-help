#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
安装手机组件 APK —— 在【小白手机】上运行
作用：把 手机组件 文件夹里的 APK 装到手机
  1. 优先 adb 自动安装
  2. 自动安装失败 → 推送到手机存储，提示在手机上手动点击安装
"""
import sys
import subprocess
from pathlib import Path

APK_DIR = Path(__file__).parent / "手机组件"


def run(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=90)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return -1, str(e)


def detect_device():
    code, out = run(["adb", "devices"])
    devices = []
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            devices.append(parts[0])
    return devices


def main():
    print("=" * 52)
    print("  安装手机组件（Appium 手机端程序）")
    print("=" * 52)
    print()

    devices = detect_device()
    if not devices:
        print("[ERR] 未检测到已连接的手机！")
        print("  请检查：")
        print("    1) 手机用 USB 数据线连接电脑")
        print("    2) 手机已开启「USB 调试」（设置-开发者选项）")
        print("    3) 手机弹出授权提示时点「允许」")
        input("按回车退出...")
        sys.exit(1)

    udid = devices[0]
    print(f"已连接手机: {udid}")
    print()

    apks = sorted(APK_DIR.glob("*.apk"))
    if not apks:
        print("[ERR] 「手机组件」文件夹里没有 APK 文件！")
        print("  请先在【装好 Appium 的电脑】上运行：")
        print("     提取手机组件.bat")
        print("  把生成的 手机组件 文件夹放到本工具目录里再重试。")
        input("按回车退出...")
        sys.exit(1)

    print(f"找到 {len(apks)} 个组件文件，开始安装...")
    print()

    code, out = run(["adb", "-s", udid, "shell", "pm", "list", "packages", "--user", "current", "io.appium"])
    if code or "Exception" in out or "Error:" in out:
        print(f"  ✗ 无法检查手机组件，已停止安装：{out.strip()}")
        input("按回车退出...")
        sys.exit(1)
    installed = set(out.splitlines())
    fail_list = []
    for apk in apks:
        name = apk.name
        low = name.lower()
        if "test" in low:
            pkg = "io.appium.uiautomator2.server.test"
        elif "settings" in low:
            pkg = "io.appium.settings"
        else:
            pkg = "io.appium.uiautomator2.server"

        if f"package:{pkg}" in installed:
            print(f"  ✓ {name} 已安装，跳过")
            continue

        print(f"  ⏳ 正在安装 {name} ...")
        code, out = run(["adb", "-s", udid, "install", "-r", str(apk)])
        if code == 0:
            print(f"  ✓ {name} 安装成功")
        else:
            print(f"  ✗ {name} 自动安装失败（手机权限限制）")
            print(f"    改为推送到手机，请在手机上手动点装...")
            push_code, push_out = run(
                ["adb", "-s", udid, "push", str(apk), "/sdcard/Download/" + name])
            if push_code == 0:
                print(f"    → 已推送到手机「下载/Download/{name}」")
                print(f"      请打开手机上的「文件管理」→ 下载 → 点击 {name} 安装")
            else:
                print(f"    → 推送失败: {push_out[-150:]}")
            fail_list.append(name)
        print()

    if fail_list:
        print("部分组件需要手动安装：")
        for n in fail_list:
            print(f"  - {n}")
        print()
        print("手动安装方法：手机「设置」→ 允许安装未知来源应用；")
        print("然后打开手机「文件管理」→「下载」文件夹，逐个点击安装。")
        print("（或直接把 手机组件 文件夹传到手机里点击安装）")
    else:
        print("全部组件已就绪！现在可以回到网页控制台进行标定/抢票。")

    input("按回车退出...")


if __name__ == "__main__":
    main()
