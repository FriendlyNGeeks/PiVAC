"""Same-origin HTTP dashboard and WebSocket control plane (aiohttp)."""
import asyncio
import contextlib
import json
import logging
from pathlib import Path
from aiohttp import web, WSMsgType

ASSETS = Path(__file__).resolve().parent / "dashboard" / "dist"


def create_app(state, assets=ASSETS, interval=1):
    sockets = set()

    async def status(request):
        return web.json_response(await asyncio.to_thread(state.latest_status), headers={"Cache-Control": "no-store"})

    async def websocket(request):
        origin = request.headers.get("Origin")
        if origin and origin != request.scheme + "://" + request.host:
            raise web.HTTPForbidden(text="WebSocket origin must match the controller")
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=4096, compress=False)
        await ws.prepare(request)
        sockets.add(ws)
        try:
            await ws.send_json(dict(type="status", status=await asyncio.to_thread(state.snapshot)))
            await ws.send_json(dict(type="tft_frame", frame=await asyncio.to_thread(state.tft_snapshot)))
            async for message in ws:
                if message.type != WSMsgType.TEXT:
                    continue
                request_id = None
                try:
                    command = json.loads(message.data)
                    if not isinstance(command, dict):
                        raise ValueError("Command must be an object")
                    request_id = command.get("request_id")
                    if not isinstance(request_id, str) or not 1 <= len(request_id) <= 64:
                        request_id = None
                        raise ValueError("A request_id of 1..64 characters is required")
                    if not isinstance(command.get("node_id"), str):
                        raise ValueError("node_id must be a string")
                    if command.get("type") == "set_override":
                        await asyncio.to_thread(state.set_override, command["node_id"], command.get("enabled"), command.get("percent"))
                    elif command.get("type") == "demo_fault":
                        await asyncio.to_thread(state.set_demo_fault, command["node_id"], command.get("enabled"))
                    elif command.get("type") == "demo_display" and state.demo:
                        if type(command.get("awake")) is not bool:
                            raise ValueError("awake must be boolean")
                        await asyncio.to_thread(state.set_tft_awake, command["awake"])
                    else:
                        raise ValueError("Unknown command type")
                    await ws.send_json(dict(type="ack", request_id=request_id,
                                            status=await asyncio.to_thread(state.snapshot)))
                except (ValueError, TypeError, KeyError, RuntimeError) as error:
                    await ws.send_json(dict(type="error", request_id=request_id, message=str(error),
                                            status=await asyncio.to_thread(state.snapshot)))
        finally:
            sockets.discard(ws)
        return ws

    async def index(request):
        if not (assets / "index.html").is_file():
            raise web.HTTPServiceUnavailable(text="Dashboard assets missing. Build with npm ci && npm run build in dashboard/.")
        return web.FileResponse(assets / "index.html", headers={"Cache-Control": "no-cache"})

    async def broadcast():
        last_frame = -1
        while True:
            try:
                await asyncio.to_thread(state.tick)
            except RuntimeError:
                logging.exception("Fan output failed; watchdog will retry")
            payload = dict(type="status", status=await asyncio.to_thread(state.snapshot))
            frame = await asyncio.to_thread(state.tft_snapshot)
            for ws in tuple(sockets):
                try:
                    await asyncio.wait_for(ws.send_json(payload), timeout=2)
                    if frame["sequence"] != last_frame:
                        await asyncio.wait_for(ws.send_json(dict(type="tft_frame", frame=frame)), timeout=2)
                except (ConnectionError, RuntimeError, asyncio.TimeoutError):
                    sockets.discard(ws)
                    await ws.close()
            last_frame = frame["sequence"]
            await asyncio.sleep(interval)

    async def lifecycle(app):
        worker = asyncio.create_task(broadcast())
        yield
        worker.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await worker
        await asyncio.gather(*(ws.close(code=1001, message=b"Controller stopping") for ws in tuple(sockets)))

    app = web.Application(client_max_size=4096)
    app.router.add_get("/api/status", status)
    app.router.add_get("/ws", websocket)
    app.router.add_get("/", index)
    if (assets / "assets").is_dir():
        app.router.add_static("/assets/", assets / "assets", follow_symlinks=False)
    app.cleanup_ctx.append(lifecycle)
    return app


class apiHttp:
    def __init__(self, state, host="0.0.0.0", port=80):
        self.state, self.host, self.port = state, host, port

    def start(self):
        web.run_app(create_app(self.state), host=self.host, port=self.port, handle_signals=False, print=None)
