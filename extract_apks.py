#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
提取手机组件 APK —— 在【已安装 Appium 的电脑】（你自己电脑）上运行
作用：从 Appium 安装目录中找出 UiAutomator2 相关 APK，复制到本工具的 手机组件 文件夹
"""
import os
import sys
import shutil
from pathlib import Path

OUT = Path(__file__).parent / "手机组件"
OUT.mkdir(exist_ok=True)

home = Path.home()
search_roots = []
# Appium 2.x：driver 装在用户目录 .appium 下
search_roots.append(home / ".appium")
# 旧版 / npm 全局
appdata = os.environ.get("APPDATA", "")
if appdata:
    search_roots.append(Path(appdata) / "npm" / "node_modules")
search_roots.append(home / "AppData" / "Roaming" / "npm" / "node_modules")


def collect(root):
    found = []
    if root.name == ".appium":
        # 目录小，直接全遍历
        for apk in root.rglob("*.apk"):
            found.append(apk)
    else:
        # node_modules 很大，只找 appium-uiautomator2-driver 相关
        for apk in root.glob("**/appium-uiautomator2-driver/**/*.apk"):
            found.append(apk)
        for apk in root.glob("**/appium/node_modules/**/*.apk"):
            if "uiautomator2" in apk.name.lower() or "settings" in apk.name.lower():
                found.append(apk)
    return found


def main():
    print("=" * 52)
    print("  提取手机组件 APK")
    print("=" * 52)
    all_found = []
    seen = set()
    for root in search_roots:
        if not root.exists():
            continue
        for apk in collect(root):
            if str(apk) in seen:
                continue
            seen.add(str(apk))
            all_found.append(apk)

    if not all_found:
        print()
        print("[提示] 没有找到 APK 文件。")
        print("  请确认这台电脑已经安装好 Appium：")
        print("    1) 双击过 install.bat，或手动执行过:")
        print("         npm install -g appium")
        print("         appium driver install uiautomator2")
        print("  装好后再运行本脚本。")
        input("按回车退出...")
        sys.exit(1)

    print()
    for apk in all_found:
        dst = OUT / apk.name
        try:
            shutil.copy2(apk, dst)
            print(f"  ✓ {apk.name}")
        except Exception as e:
            print(f"  ✗ {apk.name} 复制失败: {e}")

    print()
    print(f"完成！共提取 {len(all_found)} 个 APK 到文件夹：")
    print(f"  {OUT}")
    print("现在可以把这个 手机组件 文件夹随工具一起发给小白。")
    input("按回车退出...")


if __name__ == "__main__":
    main()
