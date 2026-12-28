"""Fan control is initialized explicitly, never as an import side effect."""
from hardware import PWM, load_config

hat = None


def initialize():
    global hat
    if hat is None:
        hat = PWM(load_config())
    return hat


def set_Fan_Speed(fan, speed, msg):
    initialize().set_speed(fan, speed)
    print("Fan", fan, "set", msg, flush=True)
