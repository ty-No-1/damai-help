#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
坐标标定工具 - 配合 damai_app_v2.py v3.3（坐标驱动版）使用
================================================
大麦购买页检测不到元素/文本，必须用坐标点击。
这个工具帮你把三个按钮（购买/确认/确认订单）的坐标标定好，写入 config.jsonc。
坐标统一存【比例坐标】(0~1)，换手机/换分辨率/换演出都通用。

【重要】开票前你只能看到演出详情页，选择页/观演人页要开票后才出现。
所以「确认」「确认订单」两个按钮请用【任意一场已开票的演出】预演标定：
  - 随便找一场已开票的大麦演出（点进去能直接购买的那种）
  - 走一遍 立即购买 → 确认 → 确认订单 的流程
  - OCR 会自动识别按钮位置（页面布局跨演出是统一的，位置可复用）

用法：
  python calibrate.py auto              # OCR 自动识别三个按钮，自动写入 config（推荐）
  python calibrate.py guide             # 引导式手动输入比例坐标（OCR 不可用时用）
  python calibrate.py shot              # 截屏当前页面 → 保存 screen.png
  python calibrate.py tap 0.5 0.92      # 点击测试（像素或比例）
"""
import sys
import os
import re
import time
import subprocess
import urllib.request
from contextlib import suppress
from pathlib import Path

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).parent  # exe 所在目录
else:
    BASE_DIR = Path(__file__).parent
    sys.path.insert(0, str(BASE_DIR))
import damai_app_v2 as damai

CONFIG_FILE = str(BASE_DIR / "config.jsonc")

# OCR 关键词（按优先级排列）
KEYWORDS = {
    "buy":     ["立即购买", "立即预定", "立即预订", "马上抢", "立即抢购", "立即抢"],
    "confirm": ["确定", "确认"],
    "submit":  ["立即提交", "确认订单", "确定订单", "提交订单"],
}
# 多匹配时选择策略：购买取底部中间；确认/立即提交取右下角
PREFER = {"buy": "bottom_center", "confirm": "bottom_right", "submit": "bottom_right"}

_ocr_engine = None


def get_ocr_engine():
    global _ocr_engine
    if _ocr_engine is None:
        print("  首次加载 OCR 模型（约几秒，仅标定时用一次）...")
        try:
            from rapidocr_onnxruntime import RapidOCR
            _ocr_engine = RapidOCR()
        except ImportError:
            print("  [ERR] 未安装 OCR 依赖，请先执行: pip install rapidocr_onnxruntime")
            print("  或改用手动模式: python calibrate.py guide")
            sys.exit(1)
    return _ocr_engine


def ocr_find(png_bytes, keywords):
    """OCR 识别截图，返回命中关键词的 [(text, cx, cy, score, kw)]"""
    engine = get_ocr_engine()
    try:
        result, _ = engine(png_bytes)
    except Exception:
        return []
    hits = []
    for box, text, score in result:
        t = str(text).strip()
        for kw in keywords:
            if kw in t:
                xs = [p[0] for p in box]
                ys = [p[1] for p in box]
                cx = int(sum(xs) / 4)
                cy = int(sum(ys) / 4)
                try:
                    sc = float(score)
                except (TypeError, ValueError):
                    sc = 0.0
                hits.append((t, cx, cy, sc, kw))
                break
    return hits


def pick_best(hits, prefer):
    """从多个命中里选最合适的按钮坐标"""
    if not hits:
        return None
    if prefer == "bottom_right":
        return max(hits, key=lambda h: h[2] * 10 + h[1])
    if prefer == "bottom_center":
        return max(hits, key=lambda h: h[2] * 10 + abs(h[1] - 540) / 540)
    return max(hits, key=lambda h: h[3])


def check_phone_components(udid):
    if not udid or udid.lower() == "auto":
        raise RuntimeError("未找到手机，请检查 USB 调试和连接授权")
    result = subprocess.run(
        ["adb", "-s", udid, "shell", "pm", "list", "packages", "--user", "current", "io.appium"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10,
    )
    if result.returncode or "Exception" in result.stdout or "Error:" in result.stdout:
        raise RuntimeError(f"无法检查手机组件：{(result.stderr or result.stdout).strip()}")
    installed = set(result.stdout.splitlines())
    required = ("io.appium.uiautomator2.server", "io.appium.uiautomator2.server.test")
    missing = [pkg for pkg in required if f"package:{pkg}" not in installed]
    if missing:
        raise RuntimeError(f"手机当前用户缺少 {', '.join(missing)}，请先运行「安装手机组件」")
    if "package:io.appium.settings" not in installed:
        print("  未检测到 Appium Settings，部分辅助功能可能不可用")


def connect_driver(config, appium_wait=40):
    """只轮询服务状态，标定最多创建一次会话。"""
    caps = damai.resolve_device_caps(config)
    url = config.get("server_url", "http://127.0.0.1:4723").rstrip("/") + "/status"
    deadline = time.monotonic() + appium_wait
    while True:
        try:
            with urllib.request.urlopen(url, timeout=2):
                break
        except OSError as e:
            if time.monotonic() >= deadline:
                sys.exit(f"[ERR] Appium 服务未就绪：{e}")
            time.sleep(1)
    driver = None
    try:
        check_phone_components(caps.get("udid"))
        print("  已检测到 UiAutomator2 组件，跳过安装")
        driver = damai.create_driver(config, caps, skip_server_installation=True)
        damai.apply_fast_settings(driver)
        time.sleep(2)
        damai.dismiss_popups(driver)
        return driver, caps
    except Exception as e:
        if driver is not None:
            with suppress(Exception):
                driver.quit()
        sys.exit(f"[ERR] 标定连接失败：{e}")


def screenshot(driver, filename):
    png = driver.get_screenshot_as_png()
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), filename)
    with open(path, "wb") as f:
        f.write(png)
    size = driver.get_window_size()
    print(f"  已保存截图: {path}")
    print(f"  屏幕分辨率: {size['width']} x {size['height']}")
    return path


def parse_xy(raw, w, h):
    """支持 'x y' 像素坐标 或 'rx ry' 比例坐标（0~1）"""
    parts = raw.strip().replace(",", " ").split()
    if len(parts) < 2:
        return None
    try:
        a, b = float(parts[0]), float(parts[1])
    except ValueError:
        return None
    if 0 <= a <= 1 and 0 <= b <= 1:
        return int(a * w), int(b * h)
    return int(a), int(b)


def set_config_value(text, key, value):
    """在不丢注释的前提下，更新 config.jsonc 中的某个字段"""
    pattern = r'(?m)^([ \t]*"' + re.escape(key) + r'"[ \t]*:[ \t]*)[0-9]+(?:\.[0-9]+)?'
    if re.search(pattern, text):
        return re.sub(pattern, r'\g<1>' + str(value), text, count=1)
    return text


def write_coords(coords):
    text = Path(CONFIG_FILE).read_text(encoding="utf-8")
    for key, val in coords.items():
        text = set_config_value(text, key, val)
    import json
    saved = json.loads(damai.strip_comments(text))
    if any(saved.get(k) != v for k,v in coords.items()):
        raise ValueError("坐标字段缺失或写入失败，保留原设置")
    Path(CONFIG_FILE).write_text(text, encoding="utf-8")
    print("  已写入 config.jsonc ✓")


def cmd_shot(config):
    driver, caps = connect_driver(config)
    screenshot(driver, "screen.png")
    driver.quit()
    print("  用看图软件打开 screen.png，目测按钮位置。")
    print("  或继续用 auto 模式 OCR 自动识别。")


def cmd_tap(config, args):
    if len(args) < 2:
        print("用法: python calibrate.py tap <x> <y>   或   tap <比例x> <比例y>")
        return
    driver, caps = connect_driver(config)
    size = driver.get_window_size()
    coord = parse_xy(args[0] + " " + args[1], size["width"], size["height"])
    if coord is None:
        print("坐标格式错误，示例: tap 540 2208 或 tap 0.5 0.92")
        driver.quit()
        return
    x, y = coord
    print(f"  点击 ({x},{y}) ...")
    damai.adb_tap(caps.get("udid", ""), x, y)
    time.sleep(1)
    screenshot(driver, "screen_after_tap.png")
    driver.quit()
    print("  已截图 screen_after_tap.png，查看点击位置是否正确。")


def tap_and_verify(driver, caps, name, x, y):
    """点击坐标并让用户确认是否命中，返回 True/False"""
    udid = caps.get("udid", "")
    size = driver.get_window_size()
    w, h = size["width"], size["height"]
    print(f"  将点击 ({x},{y}) ...")
    damai.adb_tap(udid, x, y)
    time.sleep(1.2)
    screenshot(driver, f"calibrate_{name}_after.png")
    ans = input("  点击后截屏已保存。位置对吗？(回车=正确 / n=重试) > ").strip().lower()
    return ans != "n"


def calibrate_one_auto(driver, caps, name, hint, keywords, prefer):
    """OCR 自动标定单个按钮：切页 → 截图 → OCR找关键词 → 点击验证"""
    size = driver.get_window_size()
    w, h = size["width"], size["height"]
    print()
    print("=" * 56)
    print(f"标定【{name}】（OCR 自动识别）")
    print("=" * 56)
    input(f"  请先把手机切到【{hint}】页面，然后按回车...")
    while True:
        png = driver.get_screenshot_as_png()
        hits = ocr_find(png, keywords)
        if hits:
            best = pick_best(hits, prefer)
            text, cx, cy, sc, kw = best
            print(f"  OCR 识别到「{text}」→ 坐标 ({cx},{cy}) 置信度 {sc:.2f}")
            if len(hits) > 1:
                others = [(x[0], x[1], x[2]) for x in hits if x != best]
                print(f"  （另有匹配: {others}，已自动选最合适的）")
            ans = input("  回车=用识别坐标点击测试 / 输入 m 手动填坐标 > ").strip().lower()
            if ans == "m":
                raw = input("  请输入坐标（像素 540 2208 或 比例 0.5 0.92）> ").strip()
                coord = parse_xy(raw, w, h)
                if coord is None:
                    print("  格式错误，重来。")
                    continue
                cx, cy = coord
        else:
            print(f"  未识别到关键词（{keywords}），请输入坐标：")
            raw = input("  坐标（像素 540 2208 或 比例 0.5 0.92）> ").strip()
            coord = parse_xy(raw, w, h)
            if coord is None:
                print("  格式错误，重来。")
                continue
            cx, cy = coord
        if tap_and_verify(driver, caps, name, cx, cy):
            # 返回比例坐标（跨分辨率通用）
            return round(cx / w, 3), round(cy / h, 3)


def cmd_auto(config):
    """OCR 自动标定三个按钮（推荐）"""
    driver, caps = connect_driver(config)
    print()
    print("  OCR 自动标定开始！全程注意看手机画面。")
    print("  【提示】确认/确认订单按钮请用任意一场【已开票】的演出预演标定")
    print("  （大麦购买流程布局跨演出统一，位置可复用）")
    print()
    buy = calibrate_one_auto(driver, caps, "购买", "演出详情页（能看到'立即购买/预约'按钮）",
                             KEYWORDS["buy"], PREFER["buy"])
    confirm = calibrate_one_auto(driver, caps, "确认", "场次/票档选择页（能看到'确认'按钮）",
                                 KEYWORDS["confirm"], PREFER["confirm"])
    submit = calibrate_one_auto(driver, caps, "确认订单", "观演人确认页（能看到'确认订单'按钮）",
                                KEYWORDS["submit"], PREFER["submit"])
    driver.quit()
    print()
    print("  标定结果（比例坐标）：")
    print(f"    购买: {buy}")
    print(f"    确认: {confirm}")
    print(f"    确认订单: {submit}")
    write_coords({
        "buy_button_x": buy[0], "buy_button_y": buy[1],
        "confirm_button_x": confirm[0], "confirm_button_y": confirm[1],
        "submit_button_x": submit[0], "submit_button_y": submit[1],
    })
    print("  标定完成！可以直接运行启动脚本（reserved.bat）抢票了。")


def calibrate_one_manual(driver, caps, name, hint):
    """手动标定单个按钮（无 OCR 时的 fallback）"""
    size = driver.get_window_size()
    w, h = size["width"], size["height"]
    print()
    print("=" * 56)
    print(f"标定【{name}】（手动）")
    print("=" * 56)
    input(f"  请先把手机切到【{hint}】页面，然后按回车...")
    screenshot(driver, f"calibrate_{name}.png")
    while True:
        raw = input(f"  请输入【{name}】的位置（像素 540 2208 或 比例 0.5 0.92）> ").strip()
        coord = parse_xy(raw, w, h)
        if coord is None:
            print("  格式错误，重新输入。")
            continue
        x, y = coord
        if tap_and_verify(driver, caps, name, x, y):
            return round(x / w, 3), round(y / h, 3)


def cmd_guide(config):
    """手动引导标定（OCR 不可用时用）"""
    driver, caps = connect_driver(config)
    print()
    print("  手动标定开始！全程注意看手机画面。")
    print()
    buy = calibrate_one_manual(driver, caps, "购买", "演出详情页（能看到'立即购买'按钮）")
    confirm = calibrate_one_manual(driver, caps, "确认", "场次/票档选择页（能看到'确认'按钮）")
    submit = calibrate_one_manual(driver, caps, "确认订单", "观演人确认页（能看到'确认订单'按钮）")
    driver.quit()
    print()
    print("  标定结果（比例坐标）：")
    print(f"    购买: {buy}")
    print(f"    确认: {confirm}")
    print(f"    确认订单: {submit}")
    write_coords({
        "buy_button_x": buy[0], "buy_button_y": buy[1],
        "confirm_button_x": confirm[0], "confirm_button_y": confirm[1],
        "submit_button_x": submit[0], "submit_button_y": submit[1],
    })
    print("Calibration complete; coordinates saved to config.jsonc.")


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Calibrate device button coordinates")
    parser.add_argument("command", choices=("auto", "guide", "shot", "tap"))
    parser.add_argument("coordinates", nargs="*")
    args = parser.parse_args()
    if args.command == "tap" and len(args.coordinates) != 2:
        parser.error("tap requires x and y coordinates")
    config = damai.load_config(CONFIG_FILE)
    if args.command == "tap":
        cmd_tap(config, args.coordinates)
    else:
        {"auto": cmd_auto, "guide": cmd_guide, "shot": cmd_shot}[args.command](config)


if __name__ == "__main__":
    main()
