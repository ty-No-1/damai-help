"""只读识别大麦已预约页面。仅在场次、票档与预约状态一致时写入配置。"""
import io
import json
import os
import re
import subprocess
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

from PIL import Image


def find(node, name):
    return node.find(f".//*[@resource-id='cn.damai:id/{name}']")


def bounds(node):
    return tuple(map(int, re.findall(r"-?\d+", node.get("bounds", ""))))


class NeedScroll(ValueError):
    def __init__(self, label, direction):
        super().__init__(f"请将已选{label}移到屏幕中间，再重新标定")
        self.direction = direction


def selected(group, frame, bottom, label):
    hits = []
    if group is not None:
        for row in group.findall(".//*[@resource-id='cn.damai:id/ll_perform_item']"):
            x, y, r, b = bounds(row)
            if not (0 <= x < r <= frame.width and 0 <= y < b <= frame.height):
                continue
            # 未选中的爱心是字体图标，已选中的才是 ImageView。
            heart = find(row, "image_xin")
            if heart is not None and heart.find(".//*[@class='android.widget.ImageView']") is None:
                continue
            if b > bottom:
                if heart is not None:
                    raise NeedScroll(label, -1)
                continue
            if b - y < frame.width * .09:
                if heart is not None or y < frame.height * .2:
                    raise NeedScroll(label, 1)
                continue
            # 只检查两侧边框，避免橙色“预售”标签和底部固定栏干扰。
            def highlighted(edge):
                strip = frame.crop((edge, y, edge + max(2, frame.width // 300), b))
                return sum(red > 195 and green < 145 and blue < 120
                           for red, green, blue in (strip.get_flattened_data() if hasattr(strip, "get_flattened_data")
                                                   else strip.getdata())) >= (b-y) * .35
            if highlighted(x) and highlighted(r - max(2, frame.width // 300)):
                hits.append(frame.crop((x, y, r, b)))
    if not hits:
        raise NeedScroll(label, 1 if label == "场次" else -1)
    if len(hits) != 1:
        raise ValueError(f"无法唯一确认{label}，请让已预约的场次和票档同时完整显示在手机上")
    return hits[0]


def recognize(tree, frame, engine, now):
    def texts(image):
        rows, _ = engine(image)
        return [re.sub(r"\s+", "", t).replace("：", ":") for _, t, score in rows or [] if score >= .85]

    title = find(tree, "title_tv")
    if title is None or not title.get("text"):
        title = find(tree, "tv_title")
    bar = find(tree, "btn_buy_bottom_div")
    action = find(tree, "btn_buy_view")
    if title is None or not title.get("text") or bar is None or action is None:
        raise ValueError("请打开大麦的已预约场次和票档页面")
    labels = texts(frame.crop(bounds(action)))
    if "确定" in labels and find(tree, "tv_num") is None:
        raise ValueError(f"{title.get('text')}：底部显示「确定」，未读取到张数。请选好场次和票档，预约标定需显示「已预约」。原设置已保留。")
    if "已预约" not in labels:
        raise ValueError("手机当前选择未显示「已预约」，请先在大麦确认预约，未覆盖原设置")
    bottom = bounds(bar)[1]
    session = selected(find(tree, "project_detail_perform_flowlayout"), frame, bottom, "场次")
    price = selected(find(tree, "project_detail_perform_price_flowlayout"), frame, bottom, "票档")
    lines = texts(session)
    match = re.search(r"(20\d{2})[-./年](\d{1,2})[-./月](\d{1,2})日?(?:周.|星期.)?(\d{1,2}):(\d{2})", " ".join(lines))
    tier = re.search(r"(看台|内场|票价|站票|坐席|座位|普通票)?(\d{2,6})元", " ".join(texts(price)))
    if not match or not tier:
        raise ValueError("场次日期或票价识别不完整，请保持选中行可见后重试")
    show = datetime(*map(int, match.groups()))
    sale = re.search(r"(\d{1,2})月(\d{1,2})日(\d{1,2}):(\d{2})开抢", " ".join(lines))
    sale_time = ""
    if sale:
        start = datetime(show.year, *map(int, sale.groups()))
        if start > show:
            start = start.replace(year=show.year - 1)
        sale_time = start.isoformat()
    return dict(title=title.get("text").strip(), show=show.strftime("%Y-%m-%d %H:%M"),
                tier=tier[0], opens=sale_time, read_at=now.strftime("%Y-%m-%d %H:%M:%S"))


def capture(udid, engine):
    if not udid or udid.lower() == "auto":
        raise ValueError("未找到已授权的手机")
    def read(*args):
        return subprocess.check_output(["adb", "-s", udid, *args], timeout=15,
                                       stderr=subprocess.DEVNULL)
    raw = read("exec-out", "uiautomator", "dump", "/dev/tty")
    end = b"</hierarchy>"
    if end not in raw:
        raise ValueError("读取页面失败，请解锁手机并停留在大麦预约页")
    tree = ET.fromstring(raw.split(end)[0] + end)
    if find(tree, "layout_sku") is None:
        focus = read("shell", "dumpsys", "window").decode("utf-8", "replace")
        if not any("mCurrentFocus" in line and "cn.damai/" in line and "projectdetail" in line.lower()
                   for line in focus.splitlines()):
            raise ValueError("请停在大麦已预约页面，确保场次和票档同时可见")
        def label(key):
            node = find(tree, key)
            return node.get("text", "") if node is not None else ""
        return (read("exec-out", "screencap", "-p"),
                label("info_v2_title_tv1") + label("info_v2_title_tv2"), label("tv_perform_show_time"))
    for attempt in range(3):
        with Image.open(io.BytesIO(read("exec-out", "screencap", "-p"))) as img:
            try:
                return recognize(tree, img.convert("RGB"), engine, datetime.now())
            except NeedScroll as exc:
                if attempt == 2 or find(tree, "preform_scrollview") is None:
                    raise
                focus = read("shell", "dumpsys", "window").decode("utf-8", "replace")
                if not any("mCurrentFocus" in line and "cn.damai/" in line and "sku" in line.lower()
                           for line in focus.splitlines()):
                    raise
                x, y = str(int(img.width * .95)), img.height // 2
                print("已选项被遮挡，轻滑预约列表补读…", flush=True)
                read("shell", "input", "swipe", x, str(y), x, str(y + exc.direction * (img.height // 8)), "550")
                time.sleep(.35)
        raw = read("exec-out", "uiautomator", "dump", "/dev/tty")
        if end not in raw:
            raise ValueError("页面变化，请重新标定")
        tree = ET.fromstring(raw.split(end)[0] + end)


def save(path, result):
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    values = {"keyword": result["title"], **{"reservation_" + k: v for k, v in result.items()}}
    for key, value in values.items():
        pattern = rf'(?m)(^[ \t]*"{key}"\s*:\s*)"(?:\\.|[^"\\])*"'
        encoded = json.dumps(value, ensure_ascii=False)
        text, count = re.subn(pattern, lambda m: m[1] + encoded, text, count=1)
        if not count:
            text = text.replace("{", '{\n    "' + key + '": ' + encoded + ',', 1)
    tmp = path.with_suffix(".reservation.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
