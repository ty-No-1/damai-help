"""离线回归测试，不连接手机或发送点击。"""
import unittest
import threading
from unittest.mock import Mock, patch

import damai_app_v2 as app


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.task = app.DamaiGrabber({"max_retry": 1})
        self.flow = self.task.grab
        self.flow.driver = Mock()
        self.flow.driver.get_window_size.return_value = {"width": 1080, "height": 2400}
        self.flow.refresh_screen()
        logs = patch.object(app, "log")
        logs.start()
        self.addCleanup(logs.stop)
        taps = patch.object(app, "adb_tap")
        self.tap = taps.start()
        self.addCleanup(taps.stop)

    def test_long_wait_reuses_session_and_never_taps_in_dry_run(self):
        clock = Mock()
        ticks = [0.]

        def advance(seconds):
            ticks[0] += seconds

        def now():
            advance(.0001)
            return ticks[0]

        clock.time.side_effect = now
        clock.monotonic.side_effect = now
        clock.sleep.side_effect = advance
        self.task.config["sale_time"] = app.datetime.fromtimestamp(3600, app.CST).isoformat()
        self.flow.dry_run = True
        self.flow.connect = Mock()
        with patch.object(app, "time", clock):
            self.assertTrue(self.task._wait_and_grab(2))
        self.assertAlmostEqual(ticks[0], 3598, delta=.01)
        self.assertGreater(self.flow.driver.get_window_size.call_count, 30)
        self.flow.connect.assert_not_called()
        self.tap.assert_not_called()

    def test_dead_session_recovers(self):
        self.flow.driver.get_window_size.side_effect = RuntimeError("offline")
        self.flow.connect = Mock()
        self.flow.keep_alive()
        self.flow.connect.assert_called_once()

    def test_no_remote_size_request_at_deadline(self):
        self.flow.buy_x, self.flow.buy_y = .5, .95
        self.flow._click_buy_button()
        self.tap.assert_called_once_with("", 540, 2280)
        self.flow.driver.get_window_size.assert_called_once()

    def test_retry_limit_before_backoff(self):
        self.flow.max_consecutive_fail = 1
        self.flow.grab_once = Mock(side_effect=["retry", "success"])
        self.assertFalse(self.task._grab_loop())
        self.flow.grab_once.assert_called_once()

    def test_unknown_submission_does_not_repeat(self):
        self.task.config["max_retry"] = 2
        self.flow._click_confirm_on_selection_page = Mock()
        self.flow.driver.current_package = "cn.damai"
        pages = [("buy",(10,20)),("sku",None),("submit",(30,40)),OSError("offline")]
        with patch.object(app.purchase, "inspect_screen", side_effect=pages):
            self.assertFalse(self.task._grab_loop())
        self.assertEqual(self.tap.call_count, 2)

    def test_quantity_steps(self):
        for start, target, name in [(1, 3, 'img_jia'), (3, 1, 'img_jian'), (2, 2, None)]:
            self.flow.driver.find_elements.return_value = []
            self.flow.ticket_count = target
            current = [start]
            def element(by, key):
                if key.endswith('/tv_num'):
                    return Mock(text=f'{current[0]}张')
                self.assertEqual(key, 'cn.damai:id/' + name)
                button = Mock()
                button.click.side_effect = lambda: current.__setitem__(0, current[0] + (1 if name == 'img_jia' else -1))
                return button
            self.flow.driver.find_element.side_effect = element
            self.assertEqual(self.flow.select_quantity(), target)
            self.assertEqual(current[0], target)

    def test_limit_blocks_confirmation_and_submission(self):
        self.flow.ticket_count = 7
        self.flow.driver.find_element.return_value.text = '1张'
        self.flow.driver.find_elements.return_value = [Mock(text='每笔订单限购6张')]
        self.flow.driver.current_package = "cn.damai"
        pages = [("buy",(10,20)),("sku",None),("sku",None)]
        with patch.object(app.purchase, "inspect_screen", side_effect=pages):
            self.assertFalse(self.task._grab_loop())
        self.flow.driver.find_element.return_value.click.assert_not_called()
        self.tap.assert_called_once()

    def test_invalid_quantity(self):
        for value in (0, -1, True, 1.5, '2'):
            with self.assertRaises(ValueError):
                app.GrabFlow({'ticket_count': value})

    def test_already_selected_avoids_second_lookup(self):
        self.flow.driver.find_element.return_value.text = '1张'
        self.assertEqual(self.flow.select_quantity(), 1)
        self.flow.driver.find_elements.assert_not_called()
        self.flow.driver.find_element.return_value.click.assert_not_called()

    def test_slow_screenshots_share_timeout(self):
        now = [0.0]
        def sleep(seconds):
            now[0] += seconds
        def capture():
            sleep(.6)
            return b'frame'
        self.flow._screenshot = Mock(side_effect=capture)
        self.flow._diff_ratio = Mock(return_value=0)
        with patch.object(app, "time") as clock, patch.object(app, 'PILLOW_OK', True):
            clock.monotonic.side_effect = lambda: now[0]
            clock.sleep.side_effect = sleep
            self.assertFalse(self.flow._wait_page_change(1500))
        self.assertEqual(self.flow._screenshot.call_count, 2)
        self.assertLessEqual(now[0], 1.5)

    def test_ntp_overlaps_connect(self):
        connecting = threading.Event()
        def sync(_):
            if not connecting.wait(timeout=1):
                raise RuntimeError('connection did not start')
            return {'offset': .25}
        self.flow.connect = connecting.set
        self.task.config.update(ntp_sync=True, sale_time='2026-12-14T14:00:00')
        self.task._wait_and_grab = Mock(return_value=True)
        with patch.object(app, 'sync_time_info', sync):
            self.task.run()
        self.task._wait_and_grab.assert_called_once_with(.25)

    def test_ntp_failure_uses_local_clock(self):
        self.flow.connect = Mock()
        self.task.config.update(ntp_sync=True, sale_time='2026-12-14T14:00:00')
        self.task._wait_and_grab = Mock(return_value=False)
        with patch.object(app, 'sync_time_info', side_effect=OSError('offline')):
            self.assertFalse(self.task.run())
        self.task._wait_and_grab.assert_called_once_with(0.)


if __name__ == "__main__":
    unittest.main()
