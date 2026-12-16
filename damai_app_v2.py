#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
大麦App抢票工具 - Appium版 v3.3（已预约极速版 · 坐标驱动）
================================================
流程（仅支持已预约模式，共3步）：
  1. NTP时间同步 → 精确倒计时到开票时间
  2. 开票瞬间 → 坐标点击"立即购买" → 进入场次/票档选择页（已预约无需选择）
  3. 坐标点击"确认" → 进入观演人选择页（已预约无需选择）
  4. 坐标点击"提交订单" → 停在付款页，用户手动付款

v3.3 相对 v3.2 的关键变化：
  * 放弃元素/文本检测（大麦购买页为混合渲染，UiAutomator2 拿不到可用节点）
  * 核心三步全部坐标驱动：配置坐标 > 默认坐标（底部/右下角）
  * 页面切换判断改用"截图对比"：点完按钮后轮询截屏，画面变化即认为点击生效
    → 比固定sleep更快（页面一好就继续）、且"无变化=点击无效/被拦截"自动触发重试
  * 保留：自适应重试间隔（150ms±抖动）、连续失败退避、每5次重连
  * 风控应对（行为级，不依赖文本）：连续多次点击后页面无变化 → 判定异常 → 退避并提示人工查看手机

作者：MOSS (v3.3 坐标驱动优化)
"""

import json
import purchase
import time
import sys
import re
import random
import base64
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
import subprocess
import argparse
import os
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional, Dict, Any, List, Tuple

try:
    import ntplib
except ImportError:
    ntplib = None

try:
    import requests
except ImportError:
    requests = None

try:
    from PIL import Image
    import io as _io
    PILLOW_OK = True
except ImportError:
    PILLOW_OK = False

from appium import webdriver
from appium.options.common.base import AppiumOptions
from appium.webdriver.common.appiumby import AppiumBy
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import (
    TimeoutException, NoSuchElementException
)

# ===== 北京时区 =====
CST = timezone(timedelta(hours=8))

# ===== 日志 =====
def log(level, msg):
    ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
    print(f"[{ts}] [{level}] {msg}", flush=True)

def info(msg): log("INFO", msg)
def step(msg): log("STEP", msg)
def ok(msg):   log(" OK", msg)
def warn(msg): log("WARN", msg)
def err(msg):  log("ERR",  msg)

# ==========================================
# NTP 时间同步
# ==========================================
def get_ntp_offset(server="ntp.aliyun.com"):
    if ntplib is None:
        raise RuntimeError("ntplib 未安装，请执行: pip install ntplib")
    c = ntplib.NTPClient()
    resp = c.request(server, version=3, timeout=5)
    return resp.offset

def sync_time_info(server="ntp.aliyun.com"):
    info(f"正在连接NTP服务器 {server} ...")
    offset = get_ntp_offset(server)
    local_now = datetime.now(CST)
    accurate_now = datetime.fromtimestamp(time.time() + offset, CST)
    info(f"本地时间: {local_now.strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]}")
    info(f"NTP时间:  {accurate_now.strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]}")
    info(f"时间偏差: {offset*1000:.1f}ms")
    return {"offset": offset, "accurate_now": accurate_now}

def get_accurate_time(offset):
    return datetime.fromtimestamp(time.time() + offset, CST)

def parse_sale_time(s):
    """健壮解析开票时间；支持 naive / 带时区 / Z 结尾"""
    s = s.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=CST)
    else:
        dt = dt.astimezone(CST)
    return dt

# ==========================================
# 配置加载
# ==========================================
def strip_comments(text):
    result = []
    i = 0
    in_string = False
    n = len(text)
    while i < n:
        c = text[i]
        if in_string:
            result.append(c)
            if c == '\\':
                if i + 1 < n:
                    i += 1
                    result.append(text[i])
            elif c == '"':
                in_string = False
        else:
            if c == '"':
                in_string = True
                result.append(c)
            elif c == '/' and i + 1 < n and text[i + 1] == '/':
                while i < n and text[i] != '\n':
                    i += 1
                continue
            elif c == '/' and i + 1 < n and text[i + 1] == '*':
                i += 2
                while i + 1 < n and not (text[i] == '*' and text[i + 1] == '/'):
                    i += 1
                i += 2
                continue
            else:
                result.append(c)
        i += 1
    return ''.join(result)

def load_config(path):
    raw = Path(path).read_text(encoding="utf-8")
    return json.loads(strip_comments(raw))

# ==========================================
# 设备自动检测（通过 ADB）
# ==========================================
def _adb_cmd(cmd):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, errors="replace", timeout=10)
        return r.stdout.strip()
    except Exception:
        return ""

def detect_device():
    info("正在通过 ADB 自动检测设备...")
    devices_output = _adb_cmd("adb devices")
    if not devices_output:
        warn("adb 命令执行失败，请确认 ADB 已安装且在 PATH 中")
        return {}

    lines = [l for l in devices_output.splitlines()[1:] if l.strip()]
    connected = []
    for line in lines:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            connected.append(parts[0])

    if not connected:
        err("未检测到已连接的 Android 设备！")
        err("请检查：1) USB 已连接  2) 手机已开启 USB调试  3) 已信任此电脑")
        return {}

    if len(connected) > 1:
        warn(f"检测到 {len(connected)} 台设备，使用第一台: {connected[0]}")

    udid = connected[0]
    ok(f"设备ID (udid): {udid}")

    model = _adb_cmd(f"adb -s {udid} shell getprop ro.product.model") or "Android"
    ok(f"手机型号: {model}")

    version = _adb_cmd(f"adb -s {udid} shell getprop ro.build.version.release") or "13"
    ok(f"Android版本: {version}")

    return {"udid": udid, "deviceName": model, "platformVersion": version}

def resolve_device_caps(config):
    caps = dict(config.get("device_caps", {}))
    need_auto = (
        not caps.get("udid") or caps.get("udid", "").lower() in ("auto", "") or
        not caps.get("deviceName") or caps.get("deviceName", "").lower() in ("auto", "") or
        not caps.get("platformVersion") or caps.get("platformVersion", "").lower() in ("auto", "")
    )
    if need_auto:
        detected = detect_device()
        if detected:
            for key in ("udid", "deviceName", "platformVersion"):
                val = caps.get(key, "")
                if not val or val.lower() in ("auto", ""):
                    caps[key] = detected.get(key, "")
        else:
            warn("自动检测失败，将使用配置文件中的值（可能不完整）")
    return caps

# ==========================================
# Appium 连接
# ==========================================
def create_driver(config, resolved_caps=None, *, skip_server_installation=False):
    caps = resolved_caps or resolve_device_caps(config)
    options = AppiumOptions()
    options.load_capabilities({
        "platformName": "Android",
        "automationName": "UiAutomator2",
        "deviceName": caps.get("deviceName", "Android"),
        "udid": caps.get("udid", ""),
        "platformVersion": caps.get("platformVersion", "13"),
        "appPackage": "cn.damai",
        "appActivity": ".launcher.splash.SplashMainActivity",
        "unicodeKeyboard": False,
        "resetKeyboard": False,
        "noReset": True,
        "newCommandTimeout": 300,
        "ignoreHiddenApiPolicyError": True,
        "disableWindowAnimation": True,
        "autoGrantPermissions": True,
        "skipDeviceInitialization": True,
        "skipServerInstallation": skip_server_installation,
    })
    server_url = config.get("server_url", "http://127.0.0.1:4723")
    info(f"连接 Appium → {server_url}")
    driver = webdriver.Remote(server_url, options=options)
    ok(f"连接成功: {caps.get('deviceName', '?')} ({caps.get('udid', '?')})")
    return driver

def apply_fast_settings(driver):
    driver.update_settings({
        "waitForIdleTimeout": 0,
        "actionAcknowledgmentTimeout": 0,
        "keyInjectionDelay": 0,
        "waitForSelectorTimeout": 300,
        "ignoreUnimportantViews": False,
        "allowInvisibleElements": True,
        "enableNotificationListener": False,
    })
    ok("高性能设置已应用")
    # 保持屏幕常亮：防止等待/抢票期间手机息屏导致截图或自动化卡死
    try:
        import subprocess
        udid = (driver.capabilities or {}).get("udid", "")
        cmd = ["adb", "-s", udid, "shell", "svc", "power", "stayon", "true"] if udid \
              else ["adb", "shell", "svc", "power", "stayon", "true"]
        subprocess.run(cmd, capture_output=True, timeout=10)
        ok("已保持屏幕常亮")
    except Exception:
        pass

# ==========================================
# 工具方法
# ==========================================
def adb_tap(udid, x, y):
    """通过 ADB input tap 点击坐标"""
    cmd = ["adb"] + (["-s", udid] if udid else [])
    subprocess.run(cmd + ["shell", "input", "tap", str(x), str(y)],
                   capture_output=True, check=True, timeout=10)

def dismiss_popups(driver):
    """
    关闭常见弹窗（尽力而为）。
    注意：大麦购买页元素/文本可能检测不到，这里只对"能检测到的原生弹窗"有效；
    检测不到就直接跳过，不影响主流程。
    """
    selectors = [
        (AppiumBy.ANDROID_UIAUTOMATOR, 'new UiSelector().text("我知道了")'),
        (AppiumBy.ANDROID_UIAUTOMATOR, 'new UiSelector().text("同意")'),
        (AppiumBy.ANDROID_UIAUTOMATOR, 'new UiSelector().text("同意并继续")'),
        (AppiumBy.ANDROID_UIAUTOMATOR, 'new UiSelector().text("允许")'),
        (AppiumBy.ANDROID_UIAUTOMATOR, 'new UiSelector().text("确定")'),
        (AppiumBy.ANDROID_UIAUTOMATOR, 'new UiSelector().text("关闭")'),
        (AppiumBy.ANDROID_UIAUTOMATOR, 'new UiSelector().text("跳过")'),
        (By.ID, "cn.damai:id/home_dialog_close"),
    ]
    for by, val in selectors:
        try:
            els = driver.find_elements(by, val)
            for el in els:
                if el.is_displayed():
                    try:
                        rect = el.rect
                        driver.execute_script("mobile: clickGesture", {
                            "x": rect["x"] + rect["width"] // 2,
                            "y": rect["y"] + rect["height"] // 2,
                            "duration": 50,
                        })
                    except Exception:
                        try:
                            el.click()
                        except Exception:
                            pass
                    time.sleep(0.05)
                    break
        except Exception:
            pass

# ==========================================
# 倒计时等待（最后0.5s忙等）
# ==========================================
def countdown_wait(sale_timestamp, offset, heartbeat=None):
    """长倒计时保持 Appium 会话，末段不再执行设备查询。"""
    next_ping = time.monotonic() + 90
    final_ping = sale_timestamp - time.time() - offset > 20
    next_log = 0
    while True:
        remain = sale_timestamp - (time.time() + offset)
        if remain <= 0:
            return True
        now = time.monotonic()
        if heartbeat and remain > 10 and (
            (final_ping and remain <= 20) or (remain > 30 and now >= next_ping)
        ):
            heartbeat()
            next_ping = time.monotonic() + 90
            if remain <= 20:
                final_ping = False
            continue
        if remain > 1 and now >= next_log:
            info(f"距离开票还有 {remain:.1f} 秒")
            next_log = now + (30 if remain > 60 else 5 if remain > 10 else 1)
        if remain > 20:
            time.sleep(min(15, remain - 20))
        elif remain > .002:
            time.sleep(min(1, remain - .002))


# ==========================================
# 抢票核心流程（已预约极速版 · 坐标驱动）
# ==========================================
# 可选 OCR（付款页验证用；未安装 rapidocr 时自动跳过验证，不影响主流程）
try:
    from rapidocr_onnxruntime import RapidOCR
    OCR_AVAILABLE = True
except ImportError:
    OCR_AVAILABLE = False

_ocr_engine = None


def _get_ocr_engine():
    global _ocr_engine
    if _ocr_engine is None and OCR_AVAILABLE:
        _ocr_engine = RapidOCR()
    return _ocr_engine


def ocr_find_text(png, keywords):
    """OCR 识别截图中是否含关键词，返回 [(text, cx, cy)]"""
    engine = _get_ocr_engine()
    if engine is None:
        return []
    try:
        result, _ = engine(png)
    except Exception:
        return []
    hits = []
    for box, text, score in result or []:
        t = str(text).strip()
        for kw in keywords:
            if kw in t:
                xs = [p[0] for p in box]
                ys = [p[1] for p in box]
                hits.append((t, int(sum(xs) / 4), int(sum(ys) / 4)))
                break
    return hits


# 付款页特征词（提交订单后验证是否真的进入付款页）
PAYMENT_WORDS = ["收银台", "订单提交成功", "等待付款", "待支付", "支付剩余时间", "剩余支付时间"]

OUT_OF_STOCK = ("提交缺货登记", "缺货登记", "已售罄", "暂时缺货", "暂时无票", "无票")
RESERVATION_ACTIONS = ("更新抢票预约", "提交抢票预约", "取消抢票预约", "预约抢票", "开售提醒", "立即候补", "已预约")
STOCK_ACTIONS = OUT_OF_STOCK + RESERVATION_ACTIONS + purchase.BUY + ("确定",)


def stock_action(png):
    """只识别底部操作栏，避免其他场次或票档的缺货标签干扰。"""
    if not png or not PILLOW_OK or not OCR_AVAILABLE:
        return ""
    with Image.open(_io.BytesIO(png)) as frame:
        w, h = frame.size
        strip = frame.crop((0, int(h * .92), w, h))
    rows, _ = _get_ocr_engine()(strip)
    labels = [re.sub(r"\s+", "", text) for _, text, score in (rows or []) if score >= .8]
    return next((key for key in STOCK_ACTIONS if any(key in label for label in labels)), "")


def read_stock_action(udid):
    # 不切换应用、不点击页面、不保存截图。
    def read(*args):
        return subprocess.check_output(["adb", "-s", udid, *args],
                                       stderr=subprocess.DEVNULL, timeout=8)
    window = read("shell", "dumpsys", "window").decode("utf-8", "replace")
    focus = next((line for line in window.splitlines() if "mCurrentFocus=" in line), "")
    if "cn.damai/" not in focus or not any(s in focus.lower() for s in ("sku", "projectdetail")):
        return "等待大麦选票页或演出详情页"
    return stock_action(read("exec-out", "screencap", "-p")) or "未识别到底部按钮，继续检测"


def watch_stock(config, udid="", interval=5):
    """观察手机页面，状态变化、缺货及断线都不结束监听。"""
    udid = udid or config.get("device_caps", {}).get("udid") or ""
    if udid.lower() == "auto":
        udid = ""
    count = 0
    while True:
        count += 1
        try:
            if not udid:
                devices = [row.split()[0] for row in _adb_cmd("adb devices").splitlines()
                           if len(row.split()) == 2 and row.split()[1] == "device"]
                if len(devices) == 1:
                    udid = devices[0]
            action = read_stock_action(udid) if udid else "等待连接一台已授权手机"
            if action in OUT_OF_STOCK:
                action = f"缺货 · {action}"
            elif action in RESERVATION_ACTIONS:
                action = f"预约或提醒 · {action}（未确认有票）"
            elif action in STOCK_ACTIONS:
                action = f"按钮显示「{action}」，请核对手机"
        except (subprocess.SubprocessError, OSError):
            action = "手机连接或截图暂不可用，正在重试"
        except Exception as exc:
            action = f"识别暂不可用（{type(exc).__name__}），正在重试"
        print(f"[监听] {time.strftime('%H:%M:%S')} · 第 {count} 次 · {action}", flush=True)
        time.sleep(interval)


def warmup_ocr():
    """预加载 OCR 模型（放在倒计时等待前调用，避免抢票瞬间卡加载）"""
    if not OCR_AVAILABLE:
        return False
    try:
        engine = _get_ocr_engine()
        if engine is not None and PILLOW_OK:
            from PIL import ImageDraw
            sample = Image.new("RGB", (240, 60), "white")
            ImageDraw.Draw(sample).text((20, 10), "123456789", fill="black")
            engine(sample.resize((480, 120)), use_det=False, use_cls=False)
        return engine is not None
    except Exception:
        return False


class GrabFlow:
    def __init__(self, config, driver=None):
        self.config = config
        self.driver = driver
        self._resolved_caps = None
        self._screen = None
        self.first_deadline = None
        self.buy_activity = None
        self.sku_matches = False
        self.order_verified = False
        self.dry_run = False
        self.ticket_count = config.get("ticket_count", 1)
        if type(self.ticket_count) is not int or self.ticket_count < 1:
            raise ValueError("购票数量必须为正整数")
        # 速度/风控参数（毫秒）
        self.step_interval_ms = int(config.get("step_interval_ms", 50))
        self.page_wait_timeout_ms = int(config.get("page_wait_timeout_ms", 2000))
        self.retry_interval_ms = int(config.get("retry_interval_ms", 150))
        self.retry_jitter_ms = int(config.get("retry_jitter_ms", 50))
        self.backoff_interval_ms = int(config.get("backoff_interval_ms", 400))
        self.max_consecutive_fail = int(config.get("max_consecutive_fail", 5))
        # 坐标驱动参数
        self.coord_fallback = bool(config.get("coord_fallback", True))
        # 截图对比参数（页面切换判断）
        self.use_page_change_detect = bool(config.get("use_page_change_detect", True))
        self.change_threshold = float(config.get("change_threshold", 0.02))
        # 截图不可用时的固定等待（毫秒）
        self.step_wait_fallback_ms = int(config.get("step_wait_fallback_ms", 500))
        # 按钮坐标（配置优先；0=未配置；支持比例0~1或像素）
        self.buy_x = float(config.get("buy_button_x", 0))
        self.buy_y = float(config.get("buy_button_y", 0))
        self.confirm_x = float(config.get("confirm_button_x", 0))
        self.confirm_y = float(config.get("confirm_button_y", 0))
        self.submit_x = float(config.get("submit_button_x", 0))
        self.submit_y = float(config.get("submit_button_y", 0))

    def connect(self):
        if self.driver:
            try:
                self.driver.quit()
            except Exception:
                pass
        if self._resolved_caps is None:
            self._resolved_caps = resolve_device_caps(self.config)
        self._screen = None
        if not self._resolved_caps.get("udid") or self._resolved_caps["udid"].lower() == "auto":
            raise RuntimeError("未检测到目标手机，请确认 USB 调试已授权")
        start = time.monotonic()
        self.driver = create_driver(self.config, self._resolved_caps, skip_server_installation=True)
        client = getattr(getattr(self.driver, "command_executor", None), "client_config", None)
        if client is not None:
            client.timeout = 8
        apply_fast_settings(self.driver)
        self.refresh_screen()
        ok(f"设备已就绪，连接及初始化耗时 {time.monotonic()-start:.2f} 秒")

    def refresh_screen(self):
        size = self.driver.get_window_size()
        self._screen = size["width"], size["height"]
        if min(self._screen) <= 0:
            raise RuntimeError("手机屏幕尺寸无效")

    def keep_alive(self):
        try:
            self.refresh_screen()
        except Exception as exc:
            warn(f"等待期间连接中断，正在恢复：{exc}")
            self.connect()

    def screen_size(self):
        if self._screen is None:
            self.refresh_screen()
        return self._screen

    def _get_udid(self):
        return (self._resolved_caps or {}).get("udid", "")

    # ---------- 截图对比（页面切换判断） ----------
    def _screenshot(self):
        """截取当前屏幕，返回 PNG bytes；失败返回 None"""
        if self.driver is None:
            return None
        try:
            return self.driver.get_screenshot_as_png()
        except Exception:
            try:
                return base64.b64decode(self.driver.get_screenshot_as_base64(), validate=True)
            except Exception:
                return None

    @staticmethod
    def _diff_ratio(a, b):
        """计算两张PNG缩略图(64x128)的差异比例 0~1"""
        try:
            ima = Image.open(_io.BytesIO(a)).convert("RGB").resize((64, 128))
            imb = Image.open(_io.BytesIO(b)).convert("RGB").resize((64, 128))
            pa = ima.load()
            pb = imb.load()
            diff = 0
            total = 64 * 128
            for y in range(128):
                for x in range(64):
                    da = pa[x, y]
                    db = pb[x, y]
                    diff += abs(da[0] - db[0]) + abs(da[1] - db[1]) + abs(da[2] - db[2])
            return diff / (total * 765)
        except Exception:
            return 0.0

    def _wait_page_change(self, timeout_ms=None):
        """
        等待页面发生变化（截图对比）。
        返回 True=页面已变化（点击生效）；False=超时页面无变化（点击无效/被拦截/卡住）
        若未启用截图对比或 Pillow 不可用 → 退化为固定等待，返回 True（信任点击）
        """
        if not (self.use_page_change_detect and PILLOW_OK and self.driver is not None):
            time.sleep(self.step_wait_fallback_ms / 1000.0)
            return True

        timeout_ms = timeout_ms or self.page_wait_timeout_ms
        started = time.monotonic()
        deadline = started + timeout_ms / 1000.0
        prev = self._screenshot()
        capture_cost = time.monotonic() - started
        if prev is None:
            time.sleep(max(0, min(self.step_wait_fallback_ms / 1000.0, deadline - time.monotonic())))
            return True

        # 首帧采集时间也计入预算，慢设备不再额外固定等待。
        delay = max(0, min(.15, self.step_wait_fallback_ms / 1000.0) - capture_cost)
        while time.monotonic() + delay + capture_cost < deadline:
            if delay:
                time.sleep(delay)
            started = time.monotonic()
            cur = self._screenshot()
            capture_cost = time.monotonic() - started
            delay = self.step_interval_ms / 1000.0
            if cur is not None:
                r = self._diff_ratio(prev, cur)
                if r >= self.change_threshold:
                    ok(f"页面已切换 (画面变化 {r*100:.1f}%)")
                    return True

        warn("页面在超时内无变化（点击可能未生效或被拦截）")
        return False

    # ---------- 坐标点击 ----------
    def _resolve_coord(self, cfg_x, cfg_y, default_x, default_y):
        """解析点击坐标：配置坐标(支持像素或比例0~1) > 默认坐标；返回 (x, y) 或 None"""
        if cfg_x != 0 and cfg_y != 0:
            if cfg_x <= 1.0 and cfg_y <= 1.0:
                # 比例坐标：换算成当前屏幕像素（跨分辨率通用）
                w, h = self.screen_size()
                return int(cfg_x * w), int(cfg_y * h)
            return int(cfg_x), int(cfg_y)
        if self.coord_fallback:
            return default_x, default_y
        return None

    def _click_buy_button(self):
        """点击详情页底部'立即购买'按钮（坐标驱动）"""
        udid = self._get_udid()
        w, h = self.screen_size()
        coord = self._resolve_coord(self.buy_x, self.buy_y, w // 2, int(h * 0.92))
        if coord is None:
            warn("未配置购买按钮坐标，且未启用默认坐标兜底")
            return False
        cx, cy = coord
        delay = None
        if self.first_deadline is not None:
            delay = (time.time() - self.first_deadline) * 1000
            self.first_deadline = None
        start = time.monotonic()
        if not self.dry_run:
            adb_tap(udid, cx, cy)
        elapsed = (time.monotonic() - start) * 1000
        if delay is not None:
            info(f"目标时刻至首条点击指令准备完成：{delay:+.2f} ms")
        if self.dry_run:
            info(f"演练到达购买步骤 ({cx},{cy})，未发送点击")
        else:
            info(f"购买点击指令 ({cx},{cy})，ADB 调用耗时 {elapsed:.1f} ms")
        return True

    def _sku_element(self, name):
        return self.driver.find_element(By.ID, "cn.damai:id/" + name)

    def _read_quantity(self):
        text = self._sku_element("tv_num").text.strip()
        match = re.fullmatch(r"([0-9]+)\s*张?", text)
        if not match or int(match[1]) < 1:
            raise ValueError("无法读取已选数量")
        return int(match[1])

    def select_quantity(self):
        """在已选场次、票档的页面调整数量。每次只点一下并等待回读。"""
        target = self.ticket_count
        wait = WebDriverWait(self.driver, 3, poll_frequency=.1)
        current = wait.until(lambda _: self._read_quantity(),
                             "未找到购票数量，请先在手机上选择可购买的场次和票档")
        if current == target:
            ok(f"手机已选 {current} 张，无需调整")
            return current
        limits = self.driver.find_elements(By.ID, "cn.damai:id/tv_limit_num")
        if limits:
            limit = re.search(r"限购\s*(\d+)\s*张", limits[0].text)
            if limit and target > int(limit[1]):
                raise ValueError(f"本场限购 {limit[1]} 张，设置了 {target} 张，请调整数量")
        info(f"手机已选 {current} 张，目标 {target} 张")
        while current != target:
            delta = 1 if target > current else -1
            button = self._sku_element("img_jia" if delta > 0 else "img_jian")
            if not button.is_enabled():
                raise ValueError(f"当前 {current} 张，无法调整到 {target} 张，请检查库存和限购")
            button.click()
            previous = current
            def changed(_):
                value = self._read_quantity()
                return value if value != previous else False
            current = wait.until(changed, f"数量停留在 {previous} 张，未继续操作")
            if current != previous + delta:
                raise ValueError(f"数量意外变为 {current} 张，已停止")
        ok(f"已选 {current} 张")
        return current

    def _click_confirm_on_selection_page(self):
        self.select_quantity()
        button = self._sku_element("btn_buy_view")
        if not button.is_enabled() or self._read_quantity() != self.ticket_count:
            raise ValueError("确认按钮不可用或票数发生变化")
        button.click()

    stock_labels = OUT_OF_STOCK
    booking_labels = RESERVATION_ACTIONS

    def screen_words(self, region=None, *, single_buy=False):
        if not OCR_AVAILABLE or not PILLOW_OK:
            return []
        started = time.perf_counter()
        png = None
        if region and self._get_udid():
            try:
                png = subprocess.check_output(
                    ["adb", "-s", self._get_udid(), "exec-out", "screencap", "-p"],
                    timeout=2, stderr=subprocess.DEVNULL)
                if not png.startswith(b"\x89PNG\r\n\x1a\n"):
                    png = None
            except (OSError, subprocess.SubprocessError):
                pass
        png = png or self._screenshot()
        if not png:
            return []
        captured = time.perf_counter()
        with Image.open(_io.BytesIO(png)) as frame:
            if region:
                if frame.size != self.screen_size():
                    return []
                frame = frame.crop(region)
            w, h = frame.size
            # Only used for the exact native purchase bar, never a guessed screen region.
            if single_buy and region and 2 <= w/h <= 8:
                try:
                    line, _ = _get_ocr_engine()(frame.resize((round(90*w/h),90)),
                                                use_det=False, use_cls=False)
                    if line and len(line) == 1:
                        label, score = line[0]
                        label = re.sub(r"\s+", "", label)
                        if label in purchase.BUY and score >= .96:
                            info(f"底栏「{label}」截图 {(captured-started)*1000:.0f} ms，单行识别 {(time.perf_counter()-captured)*1000:.0f} ms")
                            return [(label, region[0]+w//2, region[1]+h//2, True)]
                except (TypeError, ValueError, IndexError):
                    pass
            scale = min(1., 720 / w)
            rows, _ = _get_ocr_engine()(frame.resize((int(w*scale), int(h*scale))))
        if region:
            info(f"底栏截图 {(captured-started)*1000:.0f} ms，识别 {(time.perf_counter()-captured)*1000:.0f} ms")
        left, top = region[:2] if region else (0, 0)
        return [(re.sub(r"\s+", "", label), left + int(sum(x for x,y in box)/(4*scale)),
                 top + int(sum(y for x,y in box)/(4*scale)), True)
                for box,label,score in rows or [] if score >= .90 and box is not None and len(box) == 4]

    def prepare_detail(self):
        if self.dry_run or "sku" not in str(self.driver.current_activity).lower():
            return
        if purchase.inspect_screen(self, False)[0] == "booked":
            self._leave_booking()

    def _leave_booking(self):
        if (not getattr(self, "_returned", False) and self.driver.current_package == "cn.damai"
                and "sku" in self.driver.current_activity.lower()):
            step("已在预约选票页，返回演出详情等待开抢")
            self._returned = True
            self.driver.back()

    def grab_once(self):
        if self.dry_run:
            return "dry_run" if self._click_buy_button() else "retry"
        submitted = confirmed = entered = opened = False
        assisted = False
        last_state = None
        previous = None
        last_click = 0
        deadline = time.monotonic() + 15
        retries = 0
        try:
            while time.monotonic() < deadline:
                started = time.perf_counter()
                action, point = purchase.inspect_screen(self, submitted)
                now = time.monotonic()
                if action != last_state:
                    info(f"页面状态 {action}，本轮识别 {(time.perf_counter()-started)*1000:.0f} ms")
                    last_state = action
                if action == "changed":
                    continue
                if action == "wrong_event":
                    warn("当前演出与标定不一致，请核对手机页面")
                    return "selection_failed"
                if action == "password":
                    ok("已检测到支付密码输入页，所有操作已停止，请本人核对金额并付款")
                    return "success"
                if action in ("outside", "manual"):
                    warn("当前页面需要人工处理或已离开大麦，停止点击")
                    return "selection_failed"
                if action == "wallet":
                    if not opened:
                        info("已切换支付应用，只读等待密码提示")
                    opened = True
                elif opened:
                    # Once a wallet is opened, never act on a later return to Damai.
                    pass
                elif action == "stock":
                    info("当前缺货，转入只读监听")
                    return "watch"
                elif action == "choose":
                    if previous != action:
                        warn("尚未读取到购票张数，请在手机上选好可购场次和票档。等待页面更新，不点击确定。")
                    previous = action
                    deadline = now + 15
                elif action == "booked" and not entered:
                    self._leave_booking()
                elif action == "cashier":
                    if previous != action:
                        info("已到收银台或待付款页，停止点击，只读等待支付提示")
                    opened = True
                    previous = action
                elif action in ("buy", "sku", "submit", "again", "handoff"):
                    # Suppress repeated frames, while handling a changed page immediately.
                    # Only repeat a retry button identified on a fresh frame.
                    interval = {"sku": 1.2, "again": .20}.get(action, .55)
                    if action == previous and now-last_click < interval:
                        time.sleep(min(.08, interval - (now-last_click)))
                        continue
                    if self.driver.current_package != "cn.damai":
                        continue
                    if action == "sku":
                        if not entered:
                            if not self.sku_matches or not all(self.config.get(k) for k in ("reservation_show","reservation_tier")):
                                if previous != "unverified":
                                    warn("选票页缺少匹配的预约信息，等待返回目标演出详情页")
                                previous = "unverified"
                                time.sleep(.15)
                                continue
                            assisted = True
                            step("已进入匹配的选票页，接续选票；提交前核对场次、票价及张数")
                        try:
                            self._click_confirm_on_selection_page()
                        except Exception:
                            if purchase.inspect_screen(self, False)[0] in ("buy", "again", "stock"):
                                continue
                            raise
                        confirmed = True
                    else:
                        if action == "buy":
                            if self.buy_activity and self.driver.current_activity.lower() != self.buy_activity:
                                info("识别期间已切换页面，丢弃原购买坐标")
                                continue
                            if entered or previous == "choose":
                                step("已返回详情页，重新点击底部购买入口")
                            entered, confirmed = True, False
                            assisted = False
                            step("从演出详情进入选票页")
                        elif action == "submit":
                            if not confirmed or submitted:
                                return "unconfirmed"
                            if assisted and not self.order_verified:
                                warn("接续订单与标定信息无法完整匹配，未提交，请在手机核对")
                                return "selection_failed"
                            submitted = True
                            step("提交订单，等待大麦反馈")
                        elif action == "handoff":
                            if not submitted or getattr(self, "_handoff", False):
                                time.sleep(.15)
                                continue
                            self._handoff = True
                            step("打开待付款订单的支付入口")
                        else:
                            retries += 1
                            limit = self.config.get("max_retry", 0)
                            if limit and retries > limit:
                                warn("已达到重试上限")
                                break
                            step(f"响应繁忙或网络重试提示，第 {retries} 次")
                        if action == "buy" and self.first_deadline is not None:
                            info(f"开售至首条购买指令 {(time.time()-self.first_deadline)*1000:+.0f} ms")
                            self.first_deadline = None
                        adb_tap(self._get_udid(), *point)
                    previous = action
                    last_click = time.monotonic()
                    deadline = last_click + 15
                time.sleep(.04 if action == "again" else .10)
        except Exception as exc:
            warn(f"页面操作中断：{exc}")
            if not submitted:
                return "selection_failed"
        if submitted:
            warn("未检测到支付密码提示，请查看待付款订单或支付应用，未重复提交")
            return "unconfirmed"
        warn("未找到可操作入口，请检查目标演出详情及预约选择")
        return "retry" if not entered else "selection_failed"


# ==========================================
# 主控制器
# ==========================================
class DamaiGrabber:
    def __init__(self, config):
        self.config = config
        self.grab = GrabFlow(config)

    def run(self):
        info("=" * 50)
        info("  大麦抢票工具 (详情页启动 · 按页面操作)")
        info("=" * 50)
        info(f"演出: {self.config.get('keyword', '?')}")
        info(f"开票时间: {self.config.get('sale_time', '待检测')}")
        info("")

        info(f"每单购票数量: {self.grab.ticket_count} 张")
        # NTP 网络等待与手机连接并行。连接完成后只给校时留有限的余量。
        offset = 0.0
        if self.config.get("ntp_sync", True):
            pool = ThreadPoolExecutor(max_workers=1)
            try:
                sync = pool.submit(sync_time_info, self.config.get("ntp_server", "ntp.aliyun.com"))
                self.grab.connect()
                try:
                    timeout = .25
                    if self.config.get("sale_time"):
                        remaining = parse_sale_time(self.config["sale_time"]).timestamp() - time.time()
                        timeout = min(5, max(.25, remaining - 5))
                    offset = sync.result(timeout=timeout)["offset"]
                    ok("NTP时间同步完成")
                except FutureTimeout:
                    warn("校时仍未完成，本次使用系统时间，请核对电脑时钟")
                except Exception as exc:
                    warn(f"NTP同步失败: {exc}，将使用系统时间")
            finally:
                pool.shutdown(wait=False)
        else:
            self.grab.connect()

        self.grab.prepare_detail()
        sale_time_str = self.config.get("sale_time", "")

        if sale_time_str:
            return self._wait_and_grab(offset)
        else:
            info("未配置开票时间，直接开始抢票！")
            return self._grab_loop()

    def _wait_and_grab(self, offset):
        """等待开票然后抢票"""
        sale_time_str = self.config.get("sale_time", "")
        try:
            dt = parse_sale_time(sale_time_str)
            sale_ts = dt.timestamp()
        except Exception:
            err(f"sale_time 格式错误: {sale_time_str}")
            err("正确格式: 2026-09-19T10:00:00")
            return False

        sale_dt = datetime.fromtimestamp(sale_ts, CST)
        info(f"开票时间: {sale_dt.strftime('%Y-%m-%d %H:%M:%S')}")

        self.grab.first_deadline = sale_ts - offset
        if self.grab.first_deadline - time.time() > 30 and not self.grab.dry_run:
            # 非关键阶段加载模型，避免付款页第一次识别时才初始化。
            warmup_ocr()
        if time.time() < self.grab.first_deadline:
            step("设备已连接，开始倒计时")
            countdown_wait(sale_ts, offset, self.grab.keep_alive)
        else:
            info("开票时间已过，立即开始")
        return self._grab_loop()

    def _grab_loop(self):
        """无限重试抢票（自适应间隔 + 退避）"""
        attempt = 0
        max_retry = self.config.get("max_retry", 0)
        consec_fail = 0

        retry_base = self.grab.retry_interval_ms / 1000.0
        jitter = self.grab.retry_jitter_ms / 1000.0
        backoff = self.grab.backoff_interval_ms / 1000.0
        max_consec = self.grab.max_consecutive_fail
        risk_backoff = float(self.config.get("risk_backoff_sec", 3.0))

        while True:
            attempt += 1
            info(f"===== 第 {attempt} 次尝试 =====")

            try:
                result = self.grab.grab_once()
                if self.grab.dry_run:
                    return result == "dry_run"
                if result == "watch":
                    try:
                        self.grab.driver.quit()
                    except Exception:
                        pass
                    self.grab.driver = None
                    watch_stock(self.config, self.grab._get_udid())
                    return False
                if result == "selection_failed":
                    return False
                if result == "unconfirmed":
                    err("未确认支付密码页，已停止自动点击。请先在手机上核对订单，避免重复提交。")
                    return False
                if result == "success":
                    ok("")
                    ok("=" * 40)
                    ok(f"  已到支付密码页，共尝试 {attempt} 次")
                    ok("=" * 40)
                    return True
                consec_fail += 1
            except Exception as e:
                warn(f"第{attempt}次尝试异常: {e}")
                consec_fail += 1

            if max_retry > 0 and attempt >= max_retry:
                err(f"已达最大重试次数 {max_retry}")
                return False

            # 行为级风控判断：连续多次点击后页面都无变化 → 大概率被拦截/卡住
            if consec_fail >= max_consec:
                err(f"连续 {consec_fail} 次点击后页面无变化，可能存在验证码/风控拦截！")
                err(f"请人工查看手机，处理滑块或验证码。脚本将在 {risk_backoff:.0f} 秒后继续...")
                time.sleep(risk_backoff)
                consec_fail = 0
                continue

            # 每5次尝试重新连接一次
            if attempt % 5 == 0:
                info("每5次尝试重新连接一次...")
                try:
                    self.grab.connect()
                except Exception as e:
                    warn(f"重连失败: {e}")
                    time.sleep(2)
                consec_fail = 0
                continue

            # 自适应重试间隔：正常 150ms±抖动；连续失败退避到 400ms±抖动
            if consec_fail >= max_consec // 2:
                delay = backoff + random.uniform(0, jitter)
            else:
                delay = retry_base + random.uniform(0, jitter)
            time.sleep(delay)



# ==========================================
# 环境预检 & Appium 自动启动
# ==========================================
def fix_appium_path():
    try:
        r = subprocess.run("where appium", shell=True, capture_output=True, text=True, errors="replace", timeout=5)
        if r.returncode == 0:
            return
    except Exception:
        pass
    try:
        r = subprocess.run("npm prefix -g", shell=True, capture_output=True, text=True, errors="replace", timeout=10)
        if r.returncode == 0 and r.stdout.strip():
            npm_global = r.stdout.strip()
            current_path = os.environ.get("PATH", "")
            for d in [npm_global, os.path.join(npm_global, "bin")]:
                if os.path.isdir(d) and d not in current_path:
                    os.environ["PATH"] = d + os.pathsep + current_path
            info(f"已修复 Appium PATH: {npm_global}")
    except Exception:
        pass

def check_port(port=4723):
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(1)
        result = s.connect_ex(("127.0.0.1", port))
        s.close()
        return result == 0
    except Exception:
        return False

def ensure_appium(port=4723):
    if check_port(port):
        ok(f"Appium 服务已在运行 (端口 {port})")
        return True

    info(f"Appium 未运行，正在自动启动 (端口 {port})...")
    try:
        if sys.platform == "win32":
            subprocess.Popen(
                f'start "Appium Server" cmd /k "appium --port {port}"',
                shell=True
            )
        else:
            subprocess.Popen(
                ["appium", "--port", str(port)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
        for i in range(15):
            time.sleep(1)
            if check_port(port):
                ok(f"Appium 启动成功！(耗时 {i+1} 秒)")
                time.sleep(1)
                return True
        err("Appium 启动超时（15秒），请手动检查")
        return False
    except Exception as e:
        err(f"Appium 自动启动失败: {e}")
        return False

def preflight_check(config):
    info("=" * 50)
    info("  环境预检")
    info("=" * 50)
    all_ok = True

    info("[1/4] 检查 ADB...")
    adb_ok = False
    try:
        r = subprocess.run(["adb", "version"], capture_output=True, text=True, errors="replace", timeout=5)
        if r.returncode == 0:
            ok(f"  ADB 已安装: {r.stdout.splitlines()[0] if r.stdout else '未知版本'}")
            adb_ok = True
        else:
            err("  ADB 未安装或不在 PATH 中")
    except Exception:
        err("  ADB 未安装或不在 PATH 中")
    if not adb_ok:
        all_ok = False

    info("[2/4] 检查设备连接...")
    if adb_ok:
        devices_out = _adb_cmd("adb devices")
        lines = [l for l in devices_out.splitlines()[1:] if l.strip()]
        connected = [l.split()[0] for l in lines if len(l.split()) >= 2 and l.split()[1] == "device"]
        if connected:
            ok(f"  检测到 {len(connected)} 台设备: {', '.join(connected)}")
        else:
            err("  未检测到已连接的设备！")
            all_ok = False
    else:
        warn("  跳过（ADB不可用）")
        all_ok = False

    info("[3/4] 检查 Python 依赖...")
    deps_ok = True
    for mod, pip_name in [("appium", "Appium-Python-Client"), ("ntplib", "ntplib"), ("requests", "requests"), ("PIL", "pillow")]:
        try:
            __import__(mod)
        except ImportError:
            err(f"  缺少依赖: {pip_name}")
            deps_ok = False
    if deps_ok:
        ok("  所有依赖已安装")
    else:
        all_ok = False

    info("[4/4] 检查 Appium 服务...")
    fix_appium_path()
    port = 4723
    server_url = config.get("server_url", "")
    if server_url:
        try:
            port = int(server_url.split(":")[-1])
        except Exception:
            port = 4723
    if not ensure_appium(port):
        all_ok = False

    info("")
    if all_ok:
        ok("预检全部通过 ✓")
    else:
        err("预检发现问题，请根据上方提示修复后重试")
    return all_ok


# ==========================================
# 入口
# ==========================================
def main():
    parser = argparse.ArgumentParser(description="大麦App抢票工具 v3.3")
    parser.add_argument("--config", default="config.jsonc", help="配置文件路径")
    parser.add_argument("--skip-ntp", action="store_true", help="跳过NTP时间同步")
    parser.add_argument("--skip-wait", action="store_true", help="跳过等待直接抢票")
    parser.add_argument("--skip-preflight", action="store_true", help="跳过环境预检")
    parser.add_argument("--dry-run", action="store_true", help="连接真机，准备好后倒计时 25 秒，拦截所有购票点击")
    parser.add_argument("--watch-stock", action="store_true", help="只读监听大麦当前页面，直到手动停止")
    args = parser.parse_args()

    if getattr(sys, "frozen", False):
        # 打包为 exe 后，__file__ 指向临时解压目录，必须用 exe 所在目录
        script_dir = Path(sys.executable).parent
    else:
        script_dir = Path(__file__).parent
    os.chdir(script_dir)

    config_path = args.config
    if not Path(config_path).is_absolute():
        config_path = str(script_dir / config_path)

    try:
        config = load_config(config_path)
    except FileNotFoundError:
        print(f"[ERR] 配置文件不存在: {config_path}")
        sys.exit(1)
    except json.JSONDecodeError as e:
        print(f"[ERR] 配置文件格式错误: {e}")
        sys.exit(1)

    if args.watch_stock:
        watch_stock(config)
        return

    if args.skip_ntp:
        config["ntp_sync"] = False

    if not args.skip_preflight:
        if not preflight_check(config):
            if sys.stdin.isatty():
                input("按回车键退出...")
            sys.exit(1)
        print()

    grabber = DamaiGrabber(config)

    if args.dry_run:
        grabber.grab.dry_run = True
        config["max_retry"] = 1
        try:
            grabber.grab.connect()
            config["sale_time"] = (datetime.now(CST) + timedelta(seconds=25)).isoformat()
            if not grabber._wait_and_grab(0):
                sys.exit(1)
            return
        finally:
            if grabber.grab.driver:
                grabber.grab.driver.quit()

    if args.skip_wait:
        grabber.grab.connect()
        success = grabber._grab_loop()
    else:
        success = grabber.run()

    if grabber.grab.driver:
        try:
            grabber.grab.driver.quit()
        except Exception as exc:
            warn(f"释放会话失败：{exc}")

    if success:
        print()
        print("[ OK ] 流程完成！请在手机上手动完成付款。")
    else:
        print()
        print("[ ERR ] 流程未能完成，请检查日志。")

    if not success:
        sys.exit(1)

if __name__ == "__main__":
    main()
