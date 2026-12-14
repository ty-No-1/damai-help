#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
大麦抢票助手 - 本地网页控制台（零第三方依赖，仅用 Python 内置库）
=============================================================
功能：
  1. 配置开票时间  → 自动写入 config.jsonc 的 sale_time
  2. 一键标定      → 自动启动 Appium + 运行 rehearsal.py，实时回显日志
  3. 一键启动      → 运行 damai_app_v2.py，实时回显日志
用法：
  Windows 双击 start.bat；浏览器自动打开 http://127.0.0.1:8787
"""
import json
import os
import re
import sys
import time
import socket
import shutil
import threading
import subprocess
import webbrowser
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

# 防止 windowed（无控制台）模式下 print 崩溃
for _s in ("stdout", "stderr"):
    if getattr(sys, _s) is None:
        try:
            setattr(sys, _s, open(os.devnull, "w", encoding="utf-8"))
        except Exception:
            pass

# 控制台统一 UTF-8 输出（配合 start.bat 的 chcp 65001）
for _s in ("stdout", "stderr"):
    try:
        getattr(sys, _s).reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# ---------------- 路径 ----------------
if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).parent
else:
    BASE_DIR = Path(__file__).parent
CONFIG_FILE = BASE_DIR / "config.jsonc"
INDEX_FILE = BASE_DIR / "index.html"

PORT = 8787


class LocalHTTPServer(ThreadingHTTPServer):
    """Do not let separate Windows instances share a listening port."""
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

# ---------------- JSONC 配置读写（保留注释） ----------------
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


def load_config():
    if not CONFIG_FILE.exists():
        return {}
    raw = CONFIG_FILE.read_text(encoding="utf-8")
    return json.loads(strip_comments(raw))


def set_config_value(text, key, value):
    pattern = r'(?m)((?:^|[,{])[ \t]*"' + re.escape(key) + r'"\s*:\s*)(?:"(?:\\.|[^"\\])*"|[0-9]+)'
    if re.search(pattern, text):
        return re.sub(pattern, r'\g<1>' + str(value), text, count=1)
    return text


def save_settings(value, count):
    text = CONFIG_FILE.read_text(encoding="utf-8")
    text = set_config_value(text, "sale_time", json.dumps(value))
    if count is not None:
        if "ticket_count" in json.loads(strip_comments(text)):
            text = set_config_value(text, "ticket_count", count)
        else:
            text = text.replace("{", '{\n    "ticket_count": %d,' % count, 1)
    saved = json.loads(strip_comments(text))
    if saved.get("sale_time") != value or (count is not None and saved.get("ticket_count") != count):
        raise ValueError("配置写入失败")
    CONFIG_FILE.write_text(text, encoding="utf-8")
    return saved.get("ticket_count", 1)


def get_config_view():
    cfg = load_config()
    return {
        "sale_time": cfg.get("sale_time", ""),
        "ticket_count": cfg.get("ticket_count", 1),
        "keyword": cfg.get("keyword", ""),
        "reservation": {k: cfg.get("reservation_" + k, "") for k in
                        ("title", "show", "tier", "opens", "read_at")},
        "server_url": cfg.get("server_url", "http://127.0.0.1:4723"),
        "buy_button_x": cfg.get("buy_button_x", 0),
        "buy_button_y": cfg.get("buy_button_y", 0),
        "confirm_button_x": cfg.get("confirm_button_x", 0),
        "confirm_button_y": cfg.get("confirm_button_y", 0),
        "submit_button_x": cfg.get("submit_button_x", 0),
        "submit_button_y": cfg.get("submit_button_y", 0),
    }

# ---------------- Appium 检测与启动 ----------------
def appium_up():
    try:
        import urllib.request
        with urllib.request.urlopen("http://127.0.0.1:4723/status", timeout=2) as r:
            return r.status == 200
    except Exception:
        return False


def start_appium():
    """后台静默启动 Appium Server，返回 (进程, 错误信息)"""
    exe = shutil.which("appium") or shutil.which("appium.cmd")
    if not exe:
        return None, "未找到 appium 命令，请先运行 install.bat 完成环境安装"
    try:
        flags = 0
        if os.name == "nt":
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        p = subprocess.Popen(
            [exe],
            cwd=str(BASE_DIR),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
        return p, None
    except Exception as e:
        return None, f"Appium 启动失败: {e}"


def ensure_appium(wait_seconds=60):
    """确保 Appium 已就绪；未启动则尝试启动并等待，返回 (ok, message)"""
    if appium_up():
        return True, "Appium 已在运行"
    print("[Appium] 未检测到运行中的 Appium，正在后台启动...")
    proc, err = start_appium()
    if err:
        return False, err
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        if appium_up():
            print("[Appium] 启动成功")
            return True, "Appium 启动成功"
        time.sleep(1)
    return False, "等待 Appium 启动超时（60秒），请手动双击 start_appium 或检查环境"


# ---------------- 子进程任务管理 ----------------
_proc_lock = threading.Lock()
_running = {"proc": None, "kind": None, "last": "", "stopping": False}


def python_cmd():
    """返回调用 Python 解释器的命令；exe 打包后需改用系统 python"""
    if getattr(sys, "frozen", False):
        for c in ("python", "py"):
            exe = shutil.which(c)
            if exe:
                return [exe]
        return None
    return [sys.executable]


def can_start(kind):
    with _proc_lock:
        if _running["kind"] is not None:
            return False, f"已有任务（{_running['kind']}）正在运行，请先等它结束"
        _running.update(proc=None, kind=kind, last="", stopping=False)
        return True, ""


def mark_started(proc, kind):
    with _proc_lock:
        _running["proc"] = proc
        _running["kind"] = kind
        if os.environ.get("DAMAI_PORTABLE"):
            (BASE_DIR / "logs" / "worker.pid").write_text(str(proc.pid), encoding="ascii")
        if _running["stopping"]:
            proc.terminate()


def mark_done():
    with _proc_lock:
        _running.update(proc=None, kind=None, last="", stopping=False)
        if os.environ.get("DAMAI_PORTABLE"):
            (BASE_DIR / "logs" / "worker.pid").unlink(missing_ok=True)


def stop_watch():
    with _proc_lock:
        if _running["kind"] not in ("监听", "启动"):
            return False
        _running["stopping"] = True
        proc = _running["proc"]
        if proc is not None and proc.poll() is None:
            proc.terminate()
        return True


def background_watch(pcmd):
    # 监听的生命周期独立于浏览器连接。子进程异常退出后仍只重启只读监听。
    try:
        while True:
            with _proc_lock:
                if _running["stopping"]:
                    return
            for _ in run_subprocess(pcmd + ["-u", "damai_app_v2.py", "--watch-stock"],
                                    str(BASE_DIR), "监听", supervised=True):
                pass
            with _proc_lock:
                _running["proc"] = None
                if _running["stopping"]:
                    return
                _running["last"] = "监听进程中断，正在重新连接"
            for _ in range(20):
                if _running["stopping"]:
                    return
                time.sleep(.25)
    finally:
        mark_done()


def run_subprocess(cmd, cwd, kind, stop_on_markers=None, supervised=False):
    """启动子进程并逐行产出日志（生成器，供 SSE 使用）"""
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            errors="replace",
            encoding="utf-8",
            env=dict(os.environ, PYTHONUTF8="1"),
            bufsize=1,
        )
    except Exception as e:
        if not supervised:
            mark_done()
        yield f"[ERR] 启动失败: {e}"
        yield "\n[结束]"
        return

    mark_started(proc, kind)
    stopped = False
    try:
        for line in iter(proc.stdout.readline, ""):
            if line.startswith("[监听] "):
                with _proc_lock:
                    _running["kind"] = "监听"
                    _running["last"] = line.strip()[5:]
                continue
            yield line.rstrip("\n")
            if stop_on_markers and any(m in line for m in stop_on_markers):
                # 主程序跑完后会挂起等待 Ctrl+C，这里主动收尾
                time.sleep(1)
                try:
                    proc.terminate()
                except Exception:
                    pass
                stopped = True
                break
    finally:
        if not stopped:
            try:
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.terminate()
                except Exception:
                    pass
        if not supervised:
            mark_done()
    yield f"\n[结束] 退出码 {proc.returncode}"


# ---------------- HTTP Handler ----------------
def send_json(handler, obj, status=200):
    body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class Handler(BaseHTTPRequestHandler):
    server_version = "DamaiHelper/1.0"

    def log_message(self, fmt, *args):
        pass  # 静默访问日志

    def _read_body(self):
        length = int(self.headers.get("Content-Length", 0) or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/" or path == "/index.html":
            if INDEX_FILE.exists():
                body = INDEX_FILE.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                send_json(self, {"error": "index.html 缺失"}, 500)
        elif path == "/api/config":
            send_json(self, get_config_view())
        elif path == "/api/status":
            with _proc_lock:
                state = {k: _running[k] for k in ("kind", "last", "stopping")}
            send_json(self, {
                "appium_up": appium_up(),
                "console_pid": os.getpid(),
                "busy": state["kind"] is not None,
                **state,
            })
        else:
            send_json(self, {"error": "not found"}, 404)

    def do_POST(self):
        path = urlparse(self.path).path
        if path in ("/api/watch", "/api/watch/stop") and self.headers.get("X-Damai-Control") != "watch":
            send_json(self, {"error": "请通过本地控制台操作"}, 403)
            return
        if path == "/api/watch":
            pcmd = python_cmd()
            if not pcmd:
                send_json(self, {"error": "未找到 Python"}, 500)
                return
            started, msg = can_start("监听")
            if not started:
                send_json(self, {"error": msg}, 409)
                return
            threading.Thread(target=background_watch, args=(pcmd,), daemon=True).start()
            send_json(self, {"ok": True})
        elif path == "/api/watch/stop":
            stopped = stop_watch()
            send_json(self, {"ok": stopped, "error": "" if stopped else "没有正在运行的监听或抢票任务"}, 200 if stopped else 409)
        elif path == "/api/config":
            data = self._read_body()
            value = (data.get("sale_time") or "").strip()
            if not value:
                send_json(self, {"error": "开票时间不能为空"}, 400)
                return
            count = data.get("ticket_count")
            if "ticket_count" in data and (type(count) is not int or count < 1 or count > 9007199254740991):
                send_json(self, {"error": "购票数量必须为正整数"}, 400)
                return
            try:
                with _proc_lock:
                    if _running["kind"]:
                        send_json(self, {"error": "请在任务结束后修改设置"}, 409)
                        return
                    count = save_settings(value, count)
            except (OSError, ValueError) as exc:
                send_json(self, {"error": str(exc)}, 400)
                return
            send_json(self, {"ok": True, "sale_time": value, "ticket_count": count})
        elif path == "/api/calibrate" or path == "/api/start":
            if path == "/api/start":
                expected = self._read_body().get("ticket_count")
                config = load_config()
                if not config.get("sale_time"):
                    send_json(self, {"error": "请先设置并保存开票时间"}, 400)
                    return
                if expected is not None and expected != config.get("ticket_count", 1):
                    send_json(self, {"error": "购票数量已变更，请刷新后再启动"}, 409)
                    return
            self._stream_task(path)
        else:
            send_json(self, {"error": "not found"}, 404)

    def _stream_task(self, path):
        kind = "标定" if path == "/api/calibrate" else "启动"
        ok, msg = can_start(kind)
        if not ok:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(("data: " + json.dumps({"line": msg}, ensure_ascii=False) + "\n\n").encode("utf-8"))
            self.wfile.flush()
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()

        def emit(text):
            payload = "data: " + json.dumps({"line": text}, ensure_ascii=False) + "\n\n"
            try:
                self.wfile.write(payload.encode("utf-8"))
                self.wfile.flush()
            except Exception:
                pass

        try:
            if path == "/api/calibrate":
                emit("====== 一键标定开始 ======")
                pcmd = python_cmd()
                if pcmd is None:
                    emit("[ERR] 未找到系统 Python（exe 模式下需要电脑安装 Python）")
                    emit("[结束]")
                    mark_done()
                    return
                emit("只读识别手机已预约场次与票档，不点击手机…")
                for line in run_subprocess(
                    pcmd + ["rehearsal.py"],
                    str(BASE_DIR),
                    "标定",
                ):
                    emit(line)
                # 标定结束后回读最新坐标
                cfg = get_config_view()
                emit("====== 标定流程结束 ======")
                emit(f"当前坐标：购买({cfg['buy_button_x']},{cfg['buy_button_y']}) "
                     f"确定({cfg['confirm_button_x']},{cfg['confirm_button_y']}) "
                     f"确认订单({cfg['submit_button_x']},{cfg['submit_button_y']})")
            else:
                emit("====== 一键启动开始 ======")
                emit("提示：手机需保持在大麦【已预约】演出详情页")
                pcmd = python_cmd()
                if pcmd is None:
                    emit("[ERR] 未找到系统 Python（exe 模式下需要电脑安装 Python）")
                    emit("[结束]")
                    mark_done()
                    return
                for line in run_subprocess(
                    pcmd + ["damai_app_v2.py", "--config", "config.jsonc"],
                    str(BASE_DIR),
                    "启动",
                    stop_on_markers=("[ OK ] 流程完成", "[ ERR ] 流程未能完成"),
                ):
                    emit(line)
        except Exception as e:
            emit("[ERR] " + str(e))
            emit("[结束]")
            mark_done()

    def do_OPTIONS(self):
        self.send_response(204)
        self.end_headers()


def main():
    # 找不到 index.html 时给出提示
    if not INDEX_FILE.exists():
        print("[ERR] 缺少 index.html，请把整个文件夹完整拷贝使用")
        input("按回车退出...")
        return

    # 端口被占用时自动换
    port = PORT
    for _ in range(10):
        try:
            httpd = LocalHTTPServer(("127.0.0.1", port), Handler)
            break
        except OSError:
            port += 1
    else:
        print("[ERR] 无法启动服务")
        return

    print("=" * 52)
    print("  大麦抢票助手 · 网页控制台已启动")
    print(f"  请打开浏览器访问:  http://127.0.0.1:{port}")
    print("  关闭本窗口 = 关闭控制台")
    print("=" * 52)

    if os.environ.get("DAMAI_PORTABLE"):
        (BASE_DIR / "logs" / "console.port").write_text(str(port), encoding="ascii")
    if not os.environ.get("DAMAI_NO_BROWSER"):
        threading.Timer(1.0, lambda: webbrowser.open(f"http://127.0.0.1:{port}")).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
