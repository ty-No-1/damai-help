import unittest
import io
from unittest.mock import Mock, patch, call
from xml.etree import ElementTree as ET
from datetime import datetime
from PIL import Image, ImageDraw
import damai_app_v2 as app
import purchase
import reservation
import server


class Pages(unittest.TestCase):
    def setUp(self):
        self.driver = Mock(current_package="cn.damai", current_activity="ProjectDetailActivity")
        self.flow = app.GrabFlow({}, self.driver)
        self.flow._screen = 1080, 2400
        self.flow.screen_words = Mock(return_value=[])

    def classify(self, *labels, post=True):
        self.driver.page_source = "<root>" + "".join(
            f'<node text="{label}" bounds="[100,2200][900,2300]"/>' for label in labels) + "</root>"
        return purchase.inspect_screen(self.flow, post)[0]

    def test_dialog_priority_and_cashier(self):
        self.assertEqual(self.classify("网络波动", "继续尝试", "提交订单"), "again")
        self.assertEqual(self.classify("当前繁忙", "确定", "提交订单", post=False), "blocked")
        self.assertEqual(self.classify("立即购买", post=False), "buy")
        self.assertEqual(self.classify("立即购买"), "pending")
        self.assertEqual(self.classify("待付款", "去支付"), "handoff")
        self.assertEqual(self.classify("待付款", "去支付", "免密"), "cashier")
        self.assertEqual(self.classify("待付款", "立即支付", "继续尝试"), "cashier")
        self.assertEqual(self.classify("请输入支付密码"), "password")
        self.assertEqual(self.classify("安全验证", "继续尝试"), "manual")

    def test_wallet_only_queries_prompt(self):
        self.driver.current_package = "com.tencent.mm"
        self.driver.find_elements.return_value = []
        self.assertEqual(purchase.inspect_screen(self.flow, True)[0], "wallet")
        self.driver.find_elements.return_value = [Mock()]
        self.assertEqual(purchase.inspect_screen(self.flow, True)[0], "password")
        self.assertEqual(purchase.inspect_screen(self.flow, False)[0], "outside")
        self.flow.screen_words.assert_not_called()

    def test_sku_crop_requires_quantity(self):
        self.driver.current_activity = "NcovSkuActivity"
        self.driver.page_source = '<root><node resource-id="cn.damai:id/btn_buy_view" bounds="[666,2244][1017,2376]"/></root>'
        self.flow.screen_words.return_value = [("确定", 842, 2309, True)]
        self.assertEqual(purchase.inspect_screen(self.flow, False)[0], "choose")
        self.flow.screen_words.assert_called_once_with((666,2244,1017,2376))
        self.driver.page_source = self.driver.page_source.replace("</root>", '<node resource-id="cn.damai:id/tv_num" text="2"/></root>')
        self.assertEqual(purchase.inspect_screen(self.flow, False)[0], "sku")

    def test_return_once(self):
        self.driver.current_activity = "NcovSkuActivity"
        self.assertEqual(self.classify("已预约", post=False), "booked")
        self.flow.prepare_detail()
        self.flow.prepare_detail()
        self.driver.back.assert_called_once()

    def run_pages(self, pages):
        self.flow._click_confirm_on_selection_page = Mock()
        with patch.object(app, "adb_tap") as tap, patch.object(app, "time") as clock, \
                patch.object(purchase, "inspect_screen", side_effect=pages):
            clock.monotonic.side_effect = iter(range(200))
            clock.perf_counter.return_value = 0.
            result = self.flow.grab_once()
            return result, tap.call_args_list

    def test_return_reenter_retry_and_password(self):
        pages = [("buy",(1,1)),("sku",None)]*2 + [("submit",(2,2)),("again",(3,3)),
            ("again",(3,3)),("handoff",(4,4)),("handoff",(4,4)),("wallet",None),("password",None)]
        result, taps = self.run_pages(pages)
        self.assertEqual(result, "success")
        self.assertEqual(taps, [call("", i,i) for i in (1,1,2,3,3,4)])

    def test_cashier_disables_later_retry(self):
        result, taps = self.run_pages([("buy",(1,1)), ("sku",None), ("submit",(2,2)),
            ("cashier",None), ("again",(3,3)), ("password",None)])
        self.assertEqual(result, "success")
        self.assertEqual(taps, [call("",1,1), call("",2,2)])

    def test_fast_retry_uses_fresh_points(self):
        pages = [("buy",(1,1)), ("sku",None), ("submit",(2,2)),
                 ("again",(3,3)), ("again",(4,4)), ("again",(5,5)), ("password",None)]
        self.flow._click_confirm_on_selection_page = Mock()
        with patch.object(app, "adb_tap") as tap, patch.object(app, "time") as clock, \
                patch.object(purchase, "inspect_screen", side_effect=pages):
            # Two clock reads per repeated frame: 120 ms is too soon, 240 ms is ready.
            clock.monotonic.side_effect = (i * .06 for i in range(100))
            clock.perf_counter.return_value = 0.
            self.assertEqual(self.flow.grab_once(), "success")
            self.assertEqual(tap.call_args_list, [call("", i,i) for i in (1,2,3,5)])

    def test_wallet_launch_is_not_success(self):
        result, taps = self.run_pages([("buy",(1,1)),("sku",None),("submit",(2,2)),
            ("wallet",None)] + [("again",(3,3))]*12)
        self.assertEqual(result, "unconfirmed")
        self.assertEqual(len(taps), 2)

    def test_detail_no_second_full_ocr(self):
        self.driver.page_source = '<root/>'
        self.assertEqual(purchase.inspect_screen(self.flow,False)[0], "wait")
        self.flow.screen_words.assert_called_once_with((302,2112,1080,2400))
        self.flow.screen_words.return_value = [("立即购票",720,2290,True)]
        self.assertEqual(purchase.inspect_screen(self.flow,False), ("buy",(720,2290)))

    def test_kunming_single_line_buy_and_fallback(self):
        import calibrate, rehearsal
        for labels in (app.STOCK_ACTIONS, calibrate.KEYWORDS["buy"], rehearsal.KEYWORDS["buy"]):
            self.assertIn("立即购票", labels)
        del self.flow.screen_words
        self.driver.page_source = ('<root><node resource-id="cn.damai:id/trade_project_detail_purchase_status_bar_container_fl" '
                                   'bounds="[315,2238][1050,2373]" clickable="false"/></root>')
        png = io.BytesIO()
        Image.new("RGB", self.flow._screen).save(png, format="PNG")
        self.driver.get_screenshot_as_png.return_value = png.getvalue()
        with patch.object(app, "_get_ocr_engine") as engine:
            ocr = engine.return_value
            ocr.return_value = ([["立即购票", .986]], None)
            self.assertEqual(purchase.inspect_screen(self.flow, False), ("buy", (682,2305)))
            self.assertFalse(ocr.call_args.kwargs["use_det"])
            ocr.side_effect = [([["立即购票",.7]],None),([],None)]
            self.assertEqual(purchase.inspect_screen(self.flow,False)[0],"wait")
            self.assertEqual(self.driver.get_screenshot_as_png.call_count,2)

    def test_other_event_and_disabled_button(self):
        self.flow.config["reservation_title"] = "昆明·测试"
        self.driver.page_source = ('<root><node resource-id="cn.damai:id/info_v2_title_tv1" text="另一场"/>'
                                   '<node text="立即购票" bounds="[315,2238][1050,2373]"/></root>')
        self.assertEqual(purchase.inspect_screen(self.flow, False)[0], "wrong_event")
        self.driver.page_source = ('<root><node resource-id="cn.damai:id/trade_project_detail_purchase_status_bar_container_fl" '
                                   'bounds="[315,2238][1050,2373]" enabled="false"/></root>')
        self.assertEqual(purchase.inspect_screen(self.flow, False)[0], "wait")
        self.flow.screen_words.assert_not_called()

    def test_stale_detail_never_taps(self):
        self.driver.page_source = '<root/>'
        def changed(rect):
            self.driver.current_activity = "NcovSkuActivity"
            self.driver.page_source = '<node text="缺货登记" bounds="[300,2200][1000,2300]"/>'
            return [("立即购买",700,2250,True)]
        self.flow.screen_words.side_effect = changed
        with patch.object(app,"adb_tap") as tap:
            self.assertEqual(self.flow.grab_once(), "watch")
            tap.assert_not_called()

    def test_manual_sku_wait_then_return_to_detail(self):
        result, taps = self.run_pages([("choose",None),("buy",(1,1)),("sku",None),
            ("submit",(2,2)),("password",None)])
        self.assertEqual(result,"success")
        self.assertEqual(taps,[call("",1,1),call("",2,2)])

    def test_manual_handoff_and_mismatch(self):
        self.flow.config.update(reservation_title="昆明·测试",reservation_show="2026-12-20 19:00",
                                reservation_tier="看台317元")
        def row(t):
            return f'<node text="{t}" bounds="[20,500][500,620]"/>'
        for show,tier,count,expected in [
            ("2026.12.2019:00",317,1,True),("2026.12.1919:00",317,1,False),
            ("2026.12.2019:00",428,1,False),("2026.12.2019:00",317,2,False)]:
            self.driver.current_activity = "NcovSkuActivity"
            self.driver.page_source = ('<root><node resource-id="cn.damai:id/tv_title" text="昆明·测试"/>'
                '<node text="确定" bounds="[400,2200][1000,2300]"/></root>')
            def load_quantity(_):
                self.driver.page_source = self.driver.page_source.replace('</root>',
                    '<node resource-id="cn.damai:id/tv_num" text="1"/></root>')
            def confirm():
                self.driver.current_activity = "DmOrderActivity"
                self.driver.page_source = ('<root>'+row("【昆明】测试")+row(show)+row(f"￥{tier}.00票档")
                    +row(f"×{count}张")+'<node text="立即提交" bounds="[400,2200][1000,2300]"/></root>')
            def submit(*args):
                self.driver.page_source = '<root>'+row('请输入支付密码')+'</root>'
            with patch.object(app.time,"sleep",side_effect=load_quantity), patch.object(
                    self.flow,"_click_confirm_on_selection_page",side_effect=confirm), patch.object(
                    app,"adb_tap",side_effect=submit) as tap:
                self.assertEqual(self.flow.grab_once(),"success" if expected else "selection_failed")
                self.assertEqual(tap.call_count,int(expected))

    def test_stop_purchase(self):
        proc = Mock()
        proc.poll.return_value = None
        with patch.object(server, "_running", dict(kind="启动",proc=proc,stopping=False)):
            self.assertTrue(server.stop_watch())
            proc.terminate.assert_called_once()


class Reservation(unittest.TestCase):
    def test_calibration_skips_examples(self):
        import calibrate
        sample = '// example "buy_button_x": 0.5,\n  "buy_button_x": 0, // keep'
        self.assertEqual(calibrate.set_config_value(sample, "buy_button_x", .63),
                         sample.replace(': 0,', ': 0.63,'))

    def test_multiple_and_clipped(self):
        frame = Image.new("RGB", (500,1000), "white")
        tree = ET.fromstring('''<root>
        <n resource-id="cn.damai:id/title_tv" text="演出"/>
        <n resource-id="cn.damai:id/btn_buy_bottom_div" bounds="[0,900][500,1000]"/>
        <n resource-id="cn.damai:id/btn_buy_view" bounds="[100,900][500,980]"/>
        <n resource-id="cn.damai:id/project_detail_perform_flowlayout">
        <n resource-id="cn.damai:id/ll_perform_item" bounds="[0,100][450,200]"/>
        <n resource-id="cn.damai:id/ll_perform_item" bounds="[0,300][450,400]">
        <n resource-id="cn.damai:id/image_xin"><n class="android.widget.ImageView"/></n></n></n>
        <n resource-id="cn.damai:id/project_detail_perform_price_flowlayout">
        <n resource-id="cn.damai:id/ll_perform_item" bounds="[0,500][450,600]"/></n></root>''')
        draw = ImageDraw.Draw(frame)
        for y in (300,500):
            draw.rectangle((0,y,449,y+99),outline="red",width=2)
        engine = Mock(side_effect=[([(None,t,.99)],None) for t in
            ("已预约","2026-11-23 18:30 11月10日13:00开抢","看台428元","更新抢票预约")])
        data = reservation.recognize(tree,frame,engine,datetime(2026,11,1))
        self.assertEqual(data["tier"],"看台428元")
        self.assertEqual(data["opens"],"2026-11-10T13:00:00")
        with self.assertRaises(ValueError):
            reservation.recognize(tree,frame,engine,datetime(2026,11,1))
        with self.assertRaises(reservation.NeedScroll):
            reservation.selected(reservation.find(tree,"project_detail_perform_flowlayout"),frame,350,"场次")
