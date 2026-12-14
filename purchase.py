"""Resolve one action from a visible Damai screen. Never choose payment controls."""
import re
from xml.etree import ElementTree as ET

BUY = ("立即购买", "立即抢购", "立即抢票", "立即预订", "立即预定", "立即抢", "马上抢")
SUBMIT = ("提交订单", "立即提交", "确认提交")
RETRY = ("继续尝试", "重新尝试", "点击重试", "重试", "再试一次", "重新加载")
BUSY = ("网络波动", "网络异常", "网络开小差", "网络不给力", "繁忙", "拥挤", "拥堵",
        "人太多", "请求超时", "加载失败", "提交失败", "稍后重试", "稍后再试")
PAY = ("收银台", "订单提交成功", "等待付款", "待支付", "待付款", "支付剩余时间",
       "剩余支付时间", "立即支付", "确认支付", "去支付", "去付款", "订单已生成")
WALLETS = ("com.eg.android.AlipayGphone", "com.tencent.mm", "com.unionpay")
PASSWORD = ("请输入支付密码", "输入支付密码", "请输入付款密码", "请输入6位支付密码")


def visible_nodes(tree):
    for node in tree.iter():
        if node.get("displayed") == "false" or node.get("package", "cn.damai") != "cn.damai":
            continue
        rect = list(map(int, re.findall(r"-?\d+", node.get("bounds", ""))))
        if len(rect) != 4:
            continue
        x, y, r, b = rect
        if x >= r or y >= b:
            continue
        for attr in ("text", "content-desc"):
            label = re.sub(r"\s+", "", node.get(attr, ""))
            if label:
                yield label, (x+r)//2, (y+b)//2, node.get("enabled") != "false"


def inspect_screen(flow, submitted):
    driver = flow.driver
    package = driver.current_package
    if package != "cn.damai":
        if not submitted or package not in WALLETS:
            return "outside", None
        # Query only prompt visibility. Never capture a wallet screenshot or read input.
        query = "//*[@displayed='true' and (" + " or ".join(
            f"@text='{word}' or @content-desc='{word}'" for word in PASSWORD) + ")]"
        return ("password" if driver.find_elements("xpath", query) else "wallet"), None
    tree = ET.fromstring(driver.page_source)
    rows = list(visible_nodes(tree))
    activity = driver.current_activity.lower()
    sku = "sku" in activity or tree.find(".//*[@resource-id='cn.damai:id/layout_sku']") is not None
    detail = "projectdetail" in activity and not sku
    width, height = flow.screen_size()
    def classify():
        text = "|".join(t for t, *_ in rows)
        def button(labels, lower=0):
            points = {(x,y) for t,x,y,enabled in rows if enabled and t in labels
                      and 0 < x < width and height*lower < y < height}
            return next(iter(points)) if len(points) == 1 else None

        if any(t in text for t in ("滑动验证", "安全验证", "验证码", "重复下单", "已有未支付", "操作过于频繁")):
            return "manual", None
        if submitted:
            if button(PASSWORD):
                return "password", None
            if any(t in text for t in PAY):
                point = button(("去支付", "去付款"), .65)
                if (point and any(t in text for t in ("订单提交成功", "待付款", "待支付", "等待付款"))
                        and not any(t in text for t in ("免密", "自动扣款", "确认支付", "立即支付"))):
                    return "handoff", point
                return "cashier", None
        busy = any(t in text for t in BUSY)
        point = button(RETRY)
        if point and (busy or (submitted and button(("继续尝试",)))):
            return "again", point
        if busy or point or "继续尝试" in text:
            return "blocked", None
        if submitted:
            return "pending", None
        if button(flow.stock_labels, .84):
            return "stock", None
        if sku:
            if button(("已预约",), .84):
                return "booked", None
            if button(flow.booking_labels, .84):
                return "manual", None
            if button(("确定","确认","立即购买","下一步"), .84):
                if tree.find(".//*[@resource-id='cn.damai:id/tv_num']") is not None:
                    return "sku", None
                return "choose", None
        if detail and (point := button(BUY, .80)):
            return "buy", point
        if not sku and not detail and (point := button(SUBMIT, .78)):
            return "submit", point
        return "wait", None

    action = classify()
    if action[0] in ("wait", "blocked", "pending") and driver.current_package == "cn.damai":
        if (sku or detail) and action[0] == "wait" and not submitted:
            key = "btn_buy_view" if sku else "trade_project_detail_purchase_status_bar_container_fl"
            bar = tree.find(f".//*[@resource-id='cn.damai:id/{key}']")
            if bar is not None and bar.get("displayed") != "false" and bar.get("enabled") != "false":
                rect = tuple(map(int, re.findall(r"-?\d+", bar.get("bounds", ""))))
                if len(rect) == 4 and 0 <= rect[0] < rect[2] <= width and .8*height < rect[1] < rect[3] <= height:
                    rows = flow.screen_words(rect)
                    cropped = classify()
                    if cropped[0] in ("choose", "sku", "stock", "booked", "manual", "buy"):
                        return cropped
        extra = flow.screen_words()
        if extra:
            # A screenshot is a new frame. Do not combine old button locations with it.
            rows = extra
            action = classify()
    return action
