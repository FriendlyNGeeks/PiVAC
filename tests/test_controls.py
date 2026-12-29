import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from controls import ButtonControls


class Buttons(unittest.TestCase):
    def test_wake_button_debounces_and_extends_backlight(self):
        controls = ButtonControls(0)
        self.assertFalse(controls.update(False, False, 301)["backlight"])
        controls.update(False, True, 302)
        state = controls.update(False, True, 302.1)
        self.assertTrue(state["backlight"])
        self.assertEqual(state["events"], ["Button B pressed"])
        self.assertFalse(state["shutdown"])
        controls.update(False, False, 303)
        controls.update(False, False, 303.1)
        self.assertFalse(controls.update(False, False, 308)["backlight"])

    def test_short_shutdown_press_cancels_without_poweroff(self):
        controls = ButtonControls(0, shutdown_enabled=True)
        controls.update(False, False, 0)
        controls.update(True, False, 1)
        self.assertEqual(controls.update(True, False, 1.1)["countdown"], 5)
        controls.update(False, False, 2)
        state = controls.update(False, False, 2.1)
        self.assertIsNone(state["countdown"])
        self.assertFalse(state["shutdown"])
        self.assertFalse(controls.update(False, False, 10)["shutdown"])

    def test_shutdown_requires_five_second_hold_and_fires_once(self):
        controls = ButtonControls(0, shutdown_enabled=True)
        controls.update(False, False, 0)
        controls.update(True, False, 1)
        controls.update(True, False, 1.1)
        self.assertFalse(controls.update(True, False, 6.0)["shutdown"])
        self.assertTrue(controls.update(True, False, 6.2)["shutdown"])
        self.assertFalse(controls.update(True, False, 7)["shutdown"])

    def test_button_held_at_startup_does_not_poweroff(self):
        controls = ButtonControls(0, shutdown_enabled=True)
        controls.update(True, False, 0)
        controls.update(True, False, 0.1)
        self.assertFalse(controls.update(True, False, 20)["shutdown"])
        controls.update(False, False, 21)
        controls.update(False, False, 21.1)
        controls.update(True, False, 22)
        controls.update(True, False, 22.1)
        self.assertTrue(controls.update(True, False, 28)["shutdown"])

    def test_disabled_shutdown_and_contact_bounce_do_not_poweroff(self):
        controls = ButtonControls(0, shutdown_enabled=False)
        controls.update(True, False, 1)
        controls.update(False, False, 1.02)
        self.assertEqual(controls.update(False, False, 1.1)["events"], [])
        controls.update(True, False, 2)
        self.assertIsNone(controls.update(True, False, 10)["countdown"])
        self.assertFalse(controls.update(True, False, 20)["shutdown"])


class ResponsiveMonitor(unittest.TestCase):
    def test_buttons_are_polled_while_temperature_fetch_is_pending(self):
        from unittest.mock import Mock, patch
        import api_monitor

        class StopLoop(Exception):
            pass

        screen = api_monitor.monitor.__new__(api_monitor.monitor)
        screen.controls = ButtonControls(0)
        screen.buttonA = Mock(value=True)
        screen.buttonB = Mock()
        from unittest.mock import PropertyMock
        type(screen.buttonB).value = PropertyMock(side_effect=[True, False, False])
        screen.backlight = Mock()
        screen.disp = Mock()
        screen.screen_awake = True
        screen.state = Mock()
        screen._render = Mock()
        screen._fetch_temperatures = Mock()
        future = Mock()
        future.done.return_value = False
        executor = Mock()
        executor.submit.return_value = future
        with patch.object(api_monitor.concurrent.futures, "ThreadPoolExecutor") as factory:
            factory.return_value.__enter__.return_value = executor
            with patch.object(api_monitor.time, "monotonic", side_effect=[301, 302, 302.1]), \
                 patch.object(api_monitor.time, "sleep", side_effect=[None, None, StopLoop]):
                with self.assertRaises(StopLoop):
                    screen.start()
        self.assertTrue(screen.backlight.value)
        self.assertEqual(screen.controls.stable, (False, True))
        from unittest.mock import call
        self.assertEqual(screen.disp.set_sleep.call_args_list, [call(True), call(False)])
        executor.submit.assert_called_once()
        future.result.assert_not_called()


if __name__ == "__main__":
    unittest.main()
