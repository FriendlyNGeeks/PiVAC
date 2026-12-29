# PiVAC dashboard

The controller serves the React + Vite dashboard at `/`, machine-readable
latest values at `/api/status`, and one WebSocket at `/ws`. The browser connects
only to PiVAC on the page's origin. It makes no HTTP or WebSocket requests to
monitored boards. PiVAC continues HTTP polling of the configured `pivac` clients
or Prometheus, retains history, arbitrates fan outputs, and broadcasts the
aggregated state. Fonts and scripts are bundled locally; there are no CDN or
external font requests.

The PiVAC host strip shows its own current CPU/SoC temperature and system uptime.
These are read locally from thermal sysfs and `/proc/uptime` once per software
display frame (about once a second), including while the physical TFT sleeps,
and sent on the same WebSocket. This is host boot uptime, not dashboard session
age. Missing host sensors are labeled unavailable; the demo labels its host
values as simulated. The latest-only `/api/status` remains restricted to nodes
and does not expose host uptime or measurement timestamps.

Use the hardware-free preview below to review the interface without controlling
real fans.

## Hardware-free local preview

From the repository root:

```sh
python -m pip install -r requirements-web.txt Pillow
python scripts/preview_dashboard.py --port 8088
```

Open `http://127.0.0.1:8088/`. This serves the prebuilt dashboard and an actual
WebSocket. The simulator binds only to loopback and never imports the hardware
controller, GPIO, I2C, or fan-writing module. The prominent simulation banner
identifies generated telemetry; no actual fan is controlled. Ten minutes of
synthetic history are generated for visual review and replaced by subsequent
simulated readings. Demo nodes:

| Node | Label | Hostname | Address | PWM channel |
| --- | --- | --- | --- | --- |
| PROXMOX | Prox | proxmox.local | 192.168.5.160 | 3 |
| WATCHTOWER | Watch | watchtower.local | 192.168.5.151 | 7 |
| PEONS | Peons | peons.local | 192.168.5.158 | 11 |
| ZEROSOL | 0-Sol | zerosol.local | 192.168.5.156 | 15 |

Try a node's manual switch, change its percentage, and select Apply. The UI
waits for PiVAC's acknowledgment before showing the new accepted state. Test
sensor loss forces WATCHTOWER to full output and displays the safety reason.
Restore sensor resumes simulated readings. The demo display sleep control
changes only simulated physical-display state; the mirror remains visible and
continues updating.

For frontend development, keep the Python demo running, then:

```sh
cd dashboard
npm ci
npm run dev
```

Vite proxies `/ws` and `/api` to the local PiVAC simulator. Use the URL printed
by Vite. There is still a single browser-to-controller WebSocket.

## Fan control and safety

`fan_state.py` owns a locked state shared by the monitor, the WebSocket server,
and a one-second freshness watchdog. PWM writes happen inside that same lock,
so a network-poll result cannot race or silently replace a manual setting.
The watchdog checks freshness independently of slow node-poll requests.

With valid fresh temperatures below 59 C, automatic policy is 35% at <=40 C
and 75% above 40 C. Manual mode accepts integer PWM percentages from 0 to 100.
Missing, invalid, stale, or >=59 C readings always force 100%. The manual target
is retained but suspended while this safety policy applies; it resumes when
valid fresh readings below 59 C return. The dashboard clearly distinguishes the
requested manual target from safety-forced commanded output.

Null fan assignments remain monitoring-only and cannot be overridden. Group fan
assignments remain supported. If two node assignments share a channel, the
highest demand wins for that channel; a node cannot lower another node's safety
output. The UI flags shared-channel limits and lists the individual outputs.
The group's headline percentage is its highest commanded channel value.

The interface reports commanded PWM duty cycles. There is no tachometer/RPM
measurement or proof that a fan is physically spinning. Hardware write failures
return a command error, mark actual output unknown, and retry full output on the
watchdog tick. There is no false success acknowledgment when an output write
fails. As with the original controller, software cannot guarantee cooling after
power failure, hardware failure, or a stopped controller process.

Manual overrides survive browser disconnects and temperature polls. They are
stored only in controller memory and reset to automatic mode on restart, with
startup output held at 100% until valid telemetry arrives. Requests are not
automatically replayed after reconnection. On an acknowledgment timeout, the UI
explains that the command outcome is uncertain and refreshes from the stream.

## History and WebSocket messages

Temperature histories retain at most ten minutes and 600 points per node,
including null gaps for failed readings. The journal retains 30 events.
Histories and manual settings are not written to disk. Live controllers start
with empty histories; only the labeled demo seeds synthetic history.

On connection, `/ws` sends `status` and `tft_frame` messages. Aggregated state
and changed TFT frames are broadcast at up to one update per second. Native
WebSocket ping/pong heartbeat handles dead peers. The frontend reconnects with
bounded backoff, disables controls while disconnected or updates are overdue,
and labels the last received snapshot. It never contacts clients directly.

An override command:

```json
{"type":"set_override","request_id":"unique-string","node_id":"PROXMOX","enabled":true,"percent":60}
```

Successful commands return `{"type":"ack","request_id":"...","status":{...}}`.
Rejected commands return `type: "error"`, a matching request ID when valid, an
explanation, and current state. Unknown nodes, invalid booleans, noninteger or
out-of-range percentages, malformed messages, and unsupported command types are
rejected. Message size is limited to 4 KiB. Cross-origin browser WebSocket
connections are rejected. Demo fault/display commands are rejected by live
controllers. This is an unauthenticated LAN control interface; keep it on the
trusted controller network. It does not introduce remote-public access or an
authentication system.

## Latest-only HTTP API

`GET /api/status` is deliberately compact. It contains only `mode` and the
latest per-node `data` array, retaining the legacy name-keyed aggregate format:

```json
{
  "mode": "live",
  "data": [{"PROXMOX": {
    "name": "PROXMOX", "disName": "Prox", "temp": "46.2",
    "color": "#FFFF00", "speed": "MED", "channels": [3],
    "fan_percent": 75, "channel_outputs": {"3": 75},
    "override": false, "manual_percent": null, "status": "online",
    "safety_forced": false, "safety_reason": null
  }}]
}
```

It exposes no timestamps, sample ages, uptime, historical data, activity events,
or TFT images/metadata. Staleness is still checked internally. Unknown readings
retain the existing string `"-1"` convention. Responses use `Cache-Control:
no-store`. The richly timestamped UI history and frame updates are exclusive
to the WebSocket.

## Always-visible TFT mirror

`tft_render.py` is the shared Pillow renderer used by the physical display and
the dashboard mirror. It produces the existing 135 × 240 layout, font sizes,
text, status colors and shutdown countdown. The bundled DejaVu font makes the
renderer consistent across preview and target hosts; its license is included.
The mirror uses PNG pixels from that framebuffer, oriented with the same
rotation routine as the SPI transport and mapped to the panel's RGB565 colors.
It is not an HTML imitation of the TFT.

Physical display sleep/backlight behavior remains controlled by the existing
buttons. Software rendering and streaming continue during physical sleep. The
dashboard image stays illuminated and current; a separate small label reports
physical TFT sleep. A disconnected or unavailable mirror is explicitly labeled.
While awake, a failed SPI write does not falsely publish a successful physical
frame. Pixel values/layout match the shared render; a browser cannot reproduce
the physical panel's optical calibration or verify actual screen operation.

The hardware-free mirror uses this exact renderer with explicitly simulated
address, CPU load, uptime, and node readings. It is labeled DEMO FRAMEBUFFER.

## Packaging and checks

Build before preparing a source archive:

```sh
cd dashboard
npm ci
npm run build
```

`dashboard/dist` is intentionally included in the project for publication. The
controller's existing source installer copies these assets and refuses a source
package missing `dashboard/dist/index.html` before stopping the existing
service. It excludes `node_modules` from installation. `aiohttp` is installed in
the existing Python environment via requirements. No Node.js process, npm, Vite
server, or frontend compilation is required on a deployed board. The controller
still listens on port 80, with the dashboard at the root IP address.

Checks cover state arbitration, override persistence, concurrent polling,
watchdog staleness, invalid/unreachable/high-temperature safety, write errors,
group/null assignments, bounded history, HTTP API shape, real WebSocket commands,
origin rejection, reconnect state, TFT PNG colors/rotation/countdown, and mirror
updates while hardware sleeps. Build checks and desktop/mobile browser review
are performed locally. Actual TFT transport, GPIO/buttons, I2C fan response,
thermal sensor data, target boot services, and RK3588 controller hardware are
not validated by the demo.
