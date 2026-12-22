import asyncio
import os
import socket
import sys
from pathlib import Path
from threading import Thread
from typing import Annotated, BinaryIO, Literal

import uvicorn
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.connectors.worker import WORKER_FLAG, worker_main
from app.main import create_app

MAX_FRAME = 2048


class Startup(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    version: Annotated[int, Field(ge=2, le=2)]
    token: Annotated[
        str, StringConstraints(min_length=64, max_length=64, pattern=r"^[a-f0-9]+$")
    ]
    data_dir: Annotated[str, StringConstraints(min_length=1, max_length=1024)]
    app_version: Annotated[str, StringConstraints(min_length=1, max_length=80)]

    @field_validator("data_dir")
    @classmethod
    def absolute_directory(cls, value: str) -> str:
        if not Path(value).is_absolute():
            raise ValueError("An absolute data directory is required")
        return value


class BoundAddress(BaseModel):
    version: Literal[2] = 2
    port: int


def read_startup(control: BinaryIO) -> Startup:
    frame = control.readline(MAX_FRAME + 1)
    if len(frame) > MAX_FRAME or not frame.endswith(b"\n"):
        raise ValueError("Invalid startup frame")
    return Startup.model_validate_json(frame)


async def run_sidecar(startup: Startup, control_fd: int, reply: BinaryIO) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        if sys.platform == "win32":
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind(("127.0.0.1", 0))
        listener.listen(socket.SOMAXCONN)
        port: int = listener.getsockname()[1]
        server = uvicorn.Server(
            uvicorn.Config(
                create_app(
                    token=startup.token,
                    port=port,
                    data_dir=Path(startup.data_dir),
                    app_version=startup.app_version,
                ),
                interface="asgi3",
                loop="asyncio",
                http="h11",
                ws="none",
                log_config=None,
                access_log=False,
                proxy_headers=False,
                timeout_graceful_shutdown=1,
            )
        )
        loop = asyncio.get_running_loop()

        def watch_parent() -> None:
            try:
                # The parent ends the session by closing its end of the pipe.
                os.read(control_fd, 1)
            except OSError:
                pass
            try:
                loop.call_soon_threadsafe(setattr, server, "should_exit", True)
            except RuntimeError:
                pass  # The server already stopped.

        # Startup messages go exclusively to the private pipe inherited from Rust.
        reply.write(BoundAddress(port=port).model_dump_json().encode("ascii") + b"\n")
        reply.flush()
        Thread(target=watch_parent, daemon=True).start()
        await server.serve(sockets=[listener])
        return 0 if server.started and server.should_exit else 1


def main() -> int:
    try:
        control = sys.stdin.buffer
        startup = read_startup(control)
        return asyncio.run(run_sidecar(startup, control.fileno(), sys.stdout.buffer))
    except Exception:
        # Validation and runtime errors can include startup inputs. Return a fixed status.
        return 1


if __name__ == "__main__":
    if sys.argv[1:] == [WORKER_FLAG]:
        raise SystemExit(worker_main())
    raise SystemExit(main())
