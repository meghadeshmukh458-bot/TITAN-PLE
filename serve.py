"""TITAN-PLE WebSocket entrypoint implementing PLE protocol v1."""
import asyncio
import json
import logging
import os
import websockets

from harness import run_task

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(message)s",
)
log = logging.getLogger("titan-ple")


async def session(ws):
    try:
        first = await ws.recv()
        task = json.loads(first)
        if task.get("type") != "task" or task.get("protocol") != 1:
            await ws.send(json.dumps({"type": "error", "message": "Unsupported PLE task protocol"}))
            return
        await run_task(ws, task)
    except websockets.ConnectionClosed:
        log.warning("Evaluator closed the connection")
    except Exception as exc:
        log.exception("Unhandled task failure")
        try:
            await ws.send(json.dumps({"type": "error", "message": f"TITAN-PLE internal error: {type(exc).__name__}: {exc}"}))
        except Exception:
            pass


async def main():
    port = int(os.environ.get("PORT", "8000"))
    async with websockets.serve(
        session, "0.0.0.0", port,
        max_size=16 * 1024 * 1024,
        ping_interval=None,
        ping_timeout=None,
    ):
        log.info("TITAN-PLE listening on 0.0.0.0:%s", port)
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
