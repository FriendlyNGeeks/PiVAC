"""Fan control is initialized explicitly, never as an import side effect."""
from hardware import PWM, load_config

hat = None


def initialize():
    global hat
    if hat is None:
        hat = PWM(load_config())
    return hat


def set_Fan_Speed(fan, speed, msg):
    channels = fan if isinstance(fan, list) else [fan]
    if not channels or any(isinstance(channel, bool) or not isinstance(channel, int)
                           or not 0 <= channel < 16 for channel in channels):
        raise ValueError("Fan must be a channel from 0 to 15 or a nonempty list of channels")
    controller = initialize()
    for channel in channels:
        controller.set_speed(channel, speed)
        print("Fan", channel, "set", msg, flush=True)
