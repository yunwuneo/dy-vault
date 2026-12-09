"""Run the single-process API and release long-lived streams before Uvicorn drains requests."""

from socket import socket

import uvicorn
from fastapi import FastAPI

from app.main import create_app


class VaultServer(uvicorn.Server):
    def __init__(self, config: uvicorn.Config, app: FastAPI):
        super().__init__(config)
        self.app = app

    async def shutdown(self, sockets: list[socket] | None = None) -> None:
        bus = getattr(self.app.state, "event_bus", None)
        if bus is not None:
            bus.shutdown()
        await super().shutdown(sockets=sockets)


def main() -> None:
    app = create_app()
    config = uvicorn.Config(
        app,
        host="0.0.0.0",
        port=8080,
        workers=1,
        proxy_headers=False,
        timeout_graceful_shutdown=10,
    )
    VaultServer(config, app).run()


if __name__ == "__main__":
    main()
