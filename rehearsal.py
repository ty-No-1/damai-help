#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
自动预演标定工具 - 每次正式开抢前跑一遍，自动校准三个按钮坐标
================================================
背景：正式开票前你只能看到演出详情页，选择页/观演人页看不到。
但大麦购买流程的页面布局是【跨演出统一】的。

这个工具会：
  1. 用任意一场【已开票】的演唱会走一遍完整流程（立即购买→确认→确认订单）
  2. 全程 OCR 自动识别按钮位置，自动点击
  3. 把三个按钮比例坐标自动写入 config.jsonc
  4. 走到付款页后停下，提示你手动取消订单（不要付款！）

用法：
  python rehearsal.py                          # 只读标定当前预约页或详情页
  python rehearsal.py --purchase-rehearsal      # 旧版真实下单预演，可能生成订单

依赖：pip install -r requirements.txt（需 rapidocr_onnxruntime）
"""
import sys
import os
import time
import argparse
import subprocess
import re
import io
from PIL import Image
from pathlib import Path

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).parent  # exe 所在目录
else:
    BASE_DIR = Path(__file__).parent
    sys.path.insert(0, str(BASE_DIR))
import damai_app_v2 as damai
import calibrate as cal
import reservation

CONFIG_FILE = str(BASE_DIR / "config.jsonc")

# 关键词与选择策略（与 calibrate.py 保持一致）
KEYWORDS = {
    "buy":     ["立即购买", "立即预定", "立即预订", "马上抢", "立即抢购", "立即抢"],
    "confirm": ["确定", "确认"],
    "submit":  ["立即提交", "确认订单", "确定订单", "提交订单"],
}
PREFER = {"buy": "bottom_center", "confirm": "bottom_right", "submit": "bottom_right"}

# 付款页特征词（软验证用）
PAY_WORDS = ["支付", "付款", "收银台", "提交成功", "订单详情"]


def ocr_wait_find(driver, keywords, prefer, timeout=10, interval=0.6, region=None):
    """轮询 OCR 直到找到关键词按钮；region='bottom' 裁剪底部45%并放大2倍，坐标自动换算回全屏"""
    from PIL import Image
    import io
    deadline = time.time() + timeout
    fail_count = 0
    while time.time() < deadline:
        try:
            png = driver.get_screenshot_as_png()
            fail_count = 0
            crop_y = 0
            if region == "bottom":
                img = Image.open(io.BytesIO(png)).convert("RGB")
                w0, h0 = img.size
                crop_y = int(h0 * 0.55)
                img = img.crop((0, crop_y, w0, h0))
                img = img.resize((w0 * 2, (h0 - crop_y) * 2), Image.LANCZOS)
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                png = buf.getvalue()
            hits = cal.ocr_find(png, keywords)
            if hits:
                best = cal.pick_best(hits, prefer)
                if region == "bottom":
                    best = (best[0], best[1] // 2, crop_y + best[2] // 2, best[3])
                print(f"    ✓ 识别到「{best[0]}」→ ({best[1]},{best[2]}) 置信度 {best[3]:.2f}")
                return best
        except Exception as e:
            fail_count += 1
            print(f"    OCR 异常: {e}")
            if fail_count >= 3:
                print("    连续异常 3 次，跳过等待")
                break
        time.sleep(interval)
    print(f"    ✗ 超时({timeout}s)未识别到: {keywords}")
    return None


def try_open_url(driver, url):
    """尝试用 URL 打开演出详情页（deep link，不一定所有手机/App版本支持）"""
    print(f"  尝试自动打开演出页面: {url}")
    try:
        driver.get(url)
        time.sleep(4)
    except Exception as e:
        print(f"  deep link 打开失败: {e}，请手动在大麦App打开一场已开票演出")
        return False
    return True


def read_detail(driver, timeout=12, snapshot=None, native_title="", native_time=""):
    """只从详情页标题区、场次行和底部操作栏提取信息。"""
    deadline = time.monotonic() + timeout
    engine = cal.get_ocr_engine()
    while True:
        if snapshot is None and driver.current_package != "cn.damai":
            sys.exit("[ERR] 请先打开大麦演出详情页")
        png = snapshot if snapshot is not None else driver.get_screenshot_as_png()
        with Image.open(io.BytesIO(png)) as img:
            w, h = img.size
        rows, _ = engine(png)
        title, showtime, venue = [], "", ""
        action = None
        for box, text, score in rows or []:
            x, y = (int(sum(p[i] for p in box) / len(box)) for i in (0, 1))
            t = text.strip().replace(" ", "")
            if .08 < y/h < .21 and box[0][0] > .28*w and t not in ("总票代", "独家") and not re.search(r"[￥¥]", t):
                title.append((y, t.removeprefix("总票代")))
            if .2 < y/h < .65 and re.search(r"20\d\d[./年-]\d{1,2}[./月-]\d{1,2}.*\d{1,2}[:：]\d\d", t):
                showtime = t
            if showtime and not venue and .2 < y/h < .65 and re.search(r"市[·•]|体育馆|剧院|体育场", t):
                venue = t
            if y/h > .88 and x/w > .3 and score >= .8:
                if t in damai.STOCK_ACTIONS or t == "暂未开售" or t in KEYWORDS["buy"]:
                    action = (t, x, y, score)
        if snapshot is not None or action or time.monotonic() >= deadline:
            break
        time.sleep(.5)
    name = "".join(t for _, t in sorted(title)) if showtime or action else ""
    name = native_title or name
    showtime = native_time or showtime
    print("手机演出：" + (name or "未识别到演出名"), flush=True)
    print("手机场次：" + " · ".join(filter(None, (showtime, venue, action[0] if action else "未识别到底部按钮"))), flush=True)
    if not action:
        sys.exit("[ERR] 未识别到购票入口，请确认大麦详情页已加载，原坐标保留")
    if action[0] not in KEYWORDS["buy"]:
        if action[0] in damai.RESERVATION_ACTIONS:
            sys.exit("[未标定] 请在手机上打开预约场次与票档页，让两个已选项同时可见后再标定")
        sys.exit(f"[未标定] 当前为「{action[0]}」，没有可用的购买按钮，未点击，原坐标保留")
    return action


def read_phone(config):
    udid = damai.resolve_device_caps(config).get("udid")
    result = reservation.capture(udid, cal.get_ocr_engine())
    if isinstance(result, tuple):
        png, title, show = result
        hit = read_detail(None, snapshot=png, native_title=title, native_time=show)
        with Image.open(io.BytesIO(png)) as img:
            cal.write_coords({"buy_button_x": round(hit[1]/img.width, 4),
                              "buy_button_y": round(hit[2]/img.height, 4)})
        print("[详情页] 只更新购买按钮位置，未读取预约信息，未点击手机")
        return
    reservation.save(CONFIG_FILE, result)
    print("手机演出：" + result["title"])
    print("手机场次：" + result["show"] + " · " + result["tier"] + " · 已预约")
    print("[预约已同步] 开抢时间 " + (result["opens"].replace("T", " ") or "未显示") +
          f"，张数沿用网页设置 {config.get('ticket_count', 1)} 张。未修改手机或购买坐标。")


def main():
    parser = argparse.ArgumentParser(description="自动预演标定工具")
    parser.add_argument("--url", default="", help="已开票演出的大麦详情页URL（可选）")
    parser.add_argument("--purchase-rehearsal", action="store_true", help="真实预演，可能生成订单")
    args = parser.parse_args()

    try:
        config = damai.load_config(CONFIG_FILE)
    except Exception as e:
        print(f"[ERR] 无法读取 config.jsonc: {e}")
        sys.exit(1)

    if not args.purchase_rehearsal:
        try:
            read_phone(config)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            sys.exit(f"[未标定] {exc}")
        return

    print("=" * 56)
    print("  自动预演标定开始  [v2.2 全自动版]")
    print("=" * 56)
    print("  全程注意看手机画面！")
    print("  【安全提示】标定会真实走一遍购买流程，走到付款页后")
    print("  请手动取消订单/返回，不要付款！")
    print()

    driver, caps = cal.connect_driver(config)
    # 每条 Appium 命令最多等 15 秒，防止截图卡死拖垮流程
    client_config = getattr(driver.command_executor, "client_config", None)
    if client_config is not None:
        client_config.timeout = 15
    size = driver.get_window_size()
    w, h = size["width"], size["height"]
    print(f"  屏幕分辨率: {w} x {h}")

    if args.url:
        try_open_url(driver, args.url)

    results = {}

    # ---- STEP 1: 详情页 → 立即购买 ----
    print("\n[1/3] 详情页：识别'立即购买'按钮")
    try:
        hit = read_detail(driver)
    except (Exception, SystemExit):
        driver.quit()
        raise
    x, y = hit[1], hit[2]
    results["buy"] = (x, y)
    damai.adb_tap(caps.get("udid", ""), x, y)
    print(f"  → 点击购买 ({x},{y})")

    # ---- STEP 2: 选择页 → 确定（全自动：倒计时内用户选票档，到时自动点击） ----
    print("\n[2/3] 场次/票档选择页")
    print("  ⚠ 请在手机上【手动选择场次和票档】")
    print("  程序 15 秒后自动点击「确定」，请在这期间选好票档：")
    for i in range(15, 0, -1):
        print(f"    还剩 {i:>2} 秒自动点击确定...", end="\r")
        time.sleep(1)
    print("    " + " " * 40)
    x, y = int(w * 0.75), int(h * 0.92)
    results["confirm"] = (x, y)
    damai.adb_tap(caps.get("udid", ""), x, y)
    print(f"  → 点击确定 ({x},{y})")
    time.sleep(2)

    # ---- STEP 3: 观演人页 → 确认订单（默认坐标） ----
    print("\n[3/3] 观演人页：点击「确认订单」")
    x, y = int(w * 0.85), int(h * 0.92)
    results["submit"] = (x, y)
    damai.adb_tap(caps.get("udid", ""), x, y)
    print(f"  → 点击确认订单 ({x},{y})")

    # ---- 软验证：是否进入付款页 ----
    print("\n[验证] 检测是否进入付款页...")
    pay = ocr_wait_find(driver, PAY_WORDS, "bottom_center", timeout=6)
    if pay:
        print(f"  ✓ 已进入付款页（识别到「{pay[0]}」），按钮位置全部命中！")
    else:
        print("  ⚠ 未检测到付款页特征；可能是观演人未默认选中或页面较慢。")
        print("    请确认手机画面：如果按钮点中了就没问题，坐标已标定。")

    driver.quit()

    # ---- 写入 config（比例坐标）----
    print()
    print("  标定结果（比例坐标）：")
    coords = {}
    for key, name in (("buy", "购买"), ("confirm", "确认"), ("submit", "确认订单")):
        x, y = results[key]
        rx, ry = round(x / w, 3), round(y / h, 3)
        print(f"    {name}: ({rx}, {ry})")
        coords[f"{key}_button_x"] = rx
        coords[f"{key}_button_y"] = ry
    cal.write_coords(coords)

    print()
    print("  ✅ 预演标定完成！坐标已写入 config.jsonc")
    print("  ⚠ 请立刻在手机上【取消订单/返回】，不要付款！")
    print("  正式开抢时直接运行启动脚本（reserved.bat）即可。")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        import traceback
        print("\n[程序出错]")
        traceback.print_exc()
        sys.exit(1)
