import io
import unittest
from unittest.mock import patch, Mock

import damai_app_v2 as app
import server


class WatchTests(unittest.TestCase):
    def test_monitor_never_taps_or_stops_on_state_changes(self):
        states = ["提交缺货登记", OSError(), "更新抢票预约", "立即购买", "已售罄"]
        with patch.object(app, "read_stock_action", side_effect=states) as read, \
                patch.object(app, "adb_tap") as tap, patch("builtins.print") as output, \
                patch.object(app.time, "sleep", side_effect=[None] * 4 + [KeyboardInterrupt]):
            with self.assertRaises(KeyboardInterrupt):
                app.watch_stock({}, "test-phone")
        self.assertEqual(read.call_count, 5)
        tap.assert_not_called()
        for call, label in zip(output.call_args_list, ["缺货", "重试", "未确认有票", "立即购买", "已售罄"]):
            self.assertIn(label, call.args[0])

    def test_missing_quantity_switches_to_watch_without_click(self):
        driver = Mock(current_activity="NcovSkuActivity")
        flow = app.GrabFlow({}, driver)
        driver.current_package = "cn.damai"
        driver.get_window_size.return_value = {"width":1080,"height":2400}
        driver.page_source = '<node text="提交缺货登记" bounds="[200,2200][1000,2370]"/>'
        with patch.object(app, "adb_tap") as tap, patch.object(flow, "select_quantity") as submit:
            self.assertEqual(flow.grab_once(), "watch")
        tap.assert_not_called()
        submit.assert_not_called()

    def test_only_known_labels_are_exposed(self):
        buf = io.BytesIO()
        app.Image.new("RGB", (100, 200)).save(buf, format="PNG")
        for text, expected in [("提交缺货登记", "提交缺货登记"), ("更新抢票预约", "更新抢票预约"), ("其他文字", "")]:
            with patch.object(app, "OCR_AVAILABLE", True), patch.object(app, "_get_ocr_engine") as engine:
                engine.return_value.return_value = ([(None, text, .99)], None)
                self.assertEqual(app.stock_action(buf.getvalue()), expected)

    def test_manual_stop_and_duplicate_start(self):
        with patch.object(server, "_running", dict(proc=None, kind=None, stopping=False, last="")):
            self.assertTrue(server.can_start("监听")[0])
            self.assertFalse(server.can_start("启动")[0])
            proc = Mock()
            proc.poll.return_value = None
            server.mark_started(proc, "监听")
            self.assertTrue(server.stop_watch())
            proc.terminate.assert_called_once()
            server.mark_done()
            self.assertFalse(server.stop_watch())


if __name__ == "__main__":
    unittest.main()
