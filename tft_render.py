"""Shared TFT renderer and mirror encoder. No GPIO or display dependencies."""
import base64
import io
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

FONT = Path(__file__).resolve().parent / "public/fonts/DejaVuSans.ttf"


def rows_from_status(snapshot):
    rows = []
    for entry in snapshot["data"]:
        node = next(iter(entry.values()))
        text = node["disName"] + (": NA" if node["temp"] == "-1" else ": " + node["temp"] + "°")
        rows.append((text, node["color"]))
    return rows


def render_tft(rows, address, cpu_load, uptime_seconds, countdown=None, width=135, height=240):
    image = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(str(FONT), 22)
    small_font = ImageFont.truetype(str(FONT), 16)
    if countdown is not None:
        lines = [("Hold A to", "#FFFFFF"), ("shut down", "#FFFFFF"),
                 (str(countdown) + "s", "#FF8000"), ("Release to", "#AAAAAA"),
                 ("cancel", "#AAAAAA")]
    else:
        hours, remainder = divmod(int(uptime_seconds), 3600)
        minutes = remainder // 60
        draw.text((2, 2), address, font=small_font, fill="#FFFFFF")
        lines = [("CPU: %.2f" % cpu_load, "#AAAAAA"),
                 ("UT: %dh %02dm" % (hours, minutes), "#4488FF")]
        lines += rows or [("Fetching...", "#FF8000")]
    y = 2 if countdown is not None else 24
    for text, color in lines:
        draw.text((2, y), text, font=font, fill=color)
        y += 28
    return image


def panel_image(image, rotation):
    """Orientation used by both SPI transport and WebSocket mirror."""
    return image.rotate(rotation).convert("RGB")


def encode_frame(image, rotation):
    image = panel_image(image, rotation)
    # Represent the same RGB565 colors sent to the panel as an RGB PNG.
    red_blue = [((value >> 3) * 255 + 15) // 31 for value in range(256)]
    green = [((value >> 2) * 255 + 31) // 63 for value in range(256)]
    image = image.point(red_blue + green + red_blue)
    output = io.BytesIO()
    image.save(output, format="PNG")
    return "data:image/png;base64," + base64.b64encode(output.getvalue()).decode("ascii")
