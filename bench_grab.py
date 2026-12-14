"""Offline exercise of the actual UI classifier and purchase controller."""
from unittest.mock import Mock, patch
import damai_app_v2 as app


def run():
    driver = Mock(current_package="cn.damai")
    flow = app.GrabFlow({"ticket_count": 2}, driver)
    flow._screen = (1080, 2400)
    actions = []

    def show(activity, label, message=""):
        driver.current_activity = activity
        driver.page_source = (
            f'<root><node text="{message}" bounds="[50,500][900,900]"/>'
            '<node resource-id="cn.damai:id/tv_num" text="2张" bounds="[500,800][700,950]"/>'
            f'<node text="{label}" bounds="[400,2150][1000,2350]"/></root>'
        )

    def tapped(device, x, y):
        assert (x, y) == (700, 2250)
        actions.append(driver.current_activity)
        if driver.current_activity == "ProjectDetailActivity":
            show("NcovSkuActivity", "确定")
        elif driver.current_activity == "OrderActivity":
            show("Busy", "继续尝试", "网络波动")
        elif driver.current_activity == "Busy":
            if actions.count("Busy") == 2:
                show("Cashier", "去支付", "待付款")
        elif driver.current_activity == "Cashier":
            driver.current_package = "com.eg.android.AlipayGphone"
        else:
            raise AssertionError("unexpected click")

    confirm = Mock()
    def select():
        actions.append("confirm")
        if actions.count("confirm") == 1:
            show("ProjectDetailActivity", "立即购买")
        else:
            show("OrderActivity", "提交订单")

    confirm.click.side_effect = select
    def element(by, key):
        if key.endswith("/tv_num"):
            return Mock(text="2张")
        assert key.endswith("/btn_buy_view")
        return confirm

    driver.find_element.side_effect = element
    def prompts(by, query):
        assert by == "xpath" and "请输入支付密码" in query
        return [Mock()]
    driver.find_elements.side_effect = prompts
    show("ProjectDetailActivity", "立即购买")
    with patch.object(app, "adb_tap", side_effect=tapped):
        result = flow.grab_once()
    assert result == "success", (result, actions)
    assert actions == ["ProjectDetailActivity","confirm"] * 2 + ["OrderActivity","Busy","Busy","Cashier"], actions
    driver.get_screenshot_as_png.assert_not_called()
    print("PASS: offline UI replay, 2 tickets, one submit, two retries, password prompt")


if __name__ == "__main__":
    run()
