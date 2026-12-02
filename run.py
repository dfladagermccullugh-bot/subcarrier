from __future__ import annotations

import asyncio
import logging
import socket

import uvicorn

from src.config import get_settings


def _bind_sockets(host: str, port: int) -> list[socket.socket]:
    sockets: list[socket.socket] = []
    targets = [(socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")] if host in {"127.0.0.1", "localhost"} else [(socket.AF_INET, host), (socket.AF_INET6, "::")]
    for family, addr in targets:
        try:
            s = socket.socket(family, socket.SOCK_STREAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if family == socket.AF_INET6 and hasattr(socket, "IPV6_V6ONLY"):
                s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            s.bind((addr, port))
            s.set_inheritable(True)
            sockets.append(s)
        except OSError:
            pass
    return sockets


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    settings = get_settings()
    socks = _bind_sockets(settings.api_host, settings.api_port)
    config = uvicorn.Config("src.api.main:app", host=settings.api_host, port=settings.api_port, reload=False)
    server = uvicorn.Server(config)
    asyncio.run(server.serve(sockets=socks or None))


if __name__ == "__main__":
    main()
