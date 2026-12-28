import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hardware
import fetchFans
import fetchTemps


class Profiles(unittest.TestCase):
    def test_detects_both_boards_and_rejects_unverified_pinouts(self):
        self.assertEqual(hardware.detect_board("raspberrypi,model-zero-2-w\0brcm,bcm2837\0"), "raspberry-pi")
        self.assertEqual(hardware.detect_board("rockchip,rk3566-evb2-lp4x-v10\0rockchip,rk3566\0"), "geniatech-xpi3566-zero")
        with self.assertRaises(ValueError):
            hardware.detect_board("rockchip,rk3588")

    def test_profile_overrides_are_isolated_and_validate_unknown_keys(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "hardware.json"
            path.write_text(json.dumps(dict(board="geniatech-xpi3566-zero", spi_speed=4000000)))
            config = hardware.load_config(path)
            self.assertEqual(config["spi_bus"], 3)
            self.assertEqual(config["rotation"], 0)
            self.assertEqual(config["spi_speed"], 4000000)
            config["dc"][0] = 999
            self.assertEqual(hardware.PROFILES["geniatech-xpi3566-zero"]["dc"], [4, 20])
            path.write_text('{"board":"raspberry-pi"}')
            self.assertEqual(hardware.load_config(path)["rotation"], 180)
            path.write_text('{"board":"geniatech-xpi3566-zero","rotation":180}')
            self.assertEqual(hardware.load_config(path)["rotation"], 180)
            path.write_text('{"board":"geniatech-xpi3566-zero","rotation":90}')
            with self.assertRaises(ValueError):
                hardware.load_config(path)
            path.write_text('{"board":"raspberry-pi","spii_bus":3}')
            with self.assertRaises(ValueError):
                hardware.load_config(path)


class FanControl(unittest.TestCase):
    def test_fan_group_follows_one_temperature_and_validates_before_writing(self):
        controller = Mock()
        with patch.object(fetchFans, "initialize", return_value=controller):
            fetchFans.set_Fan_Speed([3, 7], 75, "MED")
            self.assertEqual(controller.set_speed.call_args_list,
                             [unittest.mock.call(3, 75), unittest.mock.call(7, 75)])
            controller.reset_mock()
            for invalid in ([], [3, 16], [3, True]):
                with self.assertRaises(ValueError):
                    fetchFans.set_Fan_Speed(invalid, 75, "MED")
            controller.set_speed.assert_not_called()

    def test_full_on_off_and_partial_register_writes(self):
        pwm = hardware.PWM.__new__(hardware.PWM)
        pwm.address, pwm.bus = 0x40, Mock()
        for percent, registers in [(100, [0, 16, 0, 0]), (0, [0, 0, 0, 16]), (50, [0, 0, 0, 8])]:
            pwm.set_speed(7, percent)
            pwm.bus.write_i2c_block_data.assert_called_with(0x40, 0x22, registers)
        for channel, percent in [(-1, 50), (16, 50), (True, 50), (0, -1), (0, 101), (0, float("nan"))]:
            with self.assertRaises(ValueError):
                pwm.set_speed(channel, percent)

    def test_missing_temperatures_run_full_and_59_is_high(self):
        with patch.object(fetchFans, "set_Fan_Speed") as set_speed:
            self.assertEqual(fetchTemps.get_Color(-1, 7)[1], "FAILSAFE")
            set_speed.assert_called_once_with(7, 100, "FAILSAFE")
            self.assertEqual(fetchTemps.get_Color(59, 7)[1], "HIGH")

    def test_http_fetches_are_bounded_and_failures_stay_unknown(self):
        with patch.object(fetchTemps.requests, "get", side_effect=OSError) as get:
            self.assertEqual(fetchTemps.prometheusResponse("node", "http://host", "http://ip"), "-1")
            self.assertEqual(get.call_count, 2)
            self.assertTrue(all(c.kwargs["timeout"] == (3, 5) for c in get.call_args_list))

    def test_disabling_fan_does_not_initialize_pwm(self):
        with patch.object(fetchFans, "set_Fan_Speed") as set_speed:
            fetchTemps.get_Color(90, None)
            fetchTemps.get_Color(-1, "null")
            set_speed.assert_not_called()


class GPIORequests(unittest.TestCase):
    def test_gpiod1_input_request_has_no_output_defaults(self):
        from types import SimpleNamespace
        line = Mock()
        chip = Mock()
        chip.get_line.return_value = line
        module = SimpleNamespace(Chip=Mock(return_value=chip),
                                 LINE_REQ_DIR_OUT=3, LINE_REQ_DIR_IN=2,
                                 LINE_REQ_FLAG_BIAS_PULL_UP=32)
        with patch.dict(sys.modules, gpiod=module):
            pin = hardware.GPIO([4, 17], pull_up=True)
            line.request.assert_called_once_with(consumer="pivac", type=2, flags=32)
            pin.close()


class DisplayTransport(unittest.TestCase):
    def test_sleep_blanks_panel_and_wake_waits_before_display_on(self):
        screen = hardware.Display.__new__(hardware.Display)
        screen.sleeping = False
        screen.command = Mock()
        screen.set_sleep(True)
        self.assertTrue(screen.sleeping)
        self.assertEqual(screen.command.call_args_list,
                         [unittest.mock.call(0x28), unittest.mock.call(0x10)])
        screen.command.reset_mock()
        screen.set_sleep(True)
        screen.command.assert_not_called()
        with patch.object(hardware.time, "sleep") as delay:
            screen.set_sleep(False)
            delay.assert_called_once_with(0.12)
        self.assertEqual(screen.command.call_args_list,
                         [unittest.mock.call(0x11), unittest.mock.call(0x29)])
        self.assertFalse(screen.sleeping)

    def test_spi_configuration_uses_kernel_cs_and_rgb565(self):
        from PIL import Image
        spi = Mock()
        module = Mock()
        module.SpiDev.return_value = spi
        with patch.dict(sys.modules, spidev=module), patch.object(hardware, "GPIO") as gpio, patch.object(hardware.time, "sleep"):
            config = dict(hardware.PROFILES["geniatech-xpi3566-zero"],
                          width=1, height=1, x_offset=53, y_offset=40)
            screen = hardware.Display(config)
            spi.open.assert_called_once_with(3, 0)
            self.assertFalse(spi.lsbfirst)
            self.assertEqual(spi.mode, 0)
            self.assertEqual(spi.max_speed_hz, 8000000)
            gpio.assert_called_once_with([4, 20], output=True)
            screen.image(Image.new("RGB", (1, 1), (255, 0, 0)))
            spi.writebytes2.assert_called_with(b"\xf8\x00")


if __name__ == "__main__":
    unittest.main()
