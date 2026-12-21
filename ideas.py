"""Pitch short reactions, then match them to local footage. Never trust model times or paths."""
import asyncio
import json
import os
from pathlib import Path

from pydantic import BaseModel, Field


WORKER = Path("/run/app/editor/editor.sock")



class Pitch(BaseModel):
    title: str = Field(max_length=120)
    scene: str = Field(min_length=1, max_length=200)
    episode: str = Field(default="", max_length=12)
    quotes: list[str] = Field(default_factory=list, max_length=5)
    captions: list[str] = Field(min_length=1, max_length=3)


class Brief(BaseModel):
    quote: str = Field(default="", max_length=200)
    specific: bool
    pitches: list[Pitch] = Field(min_length=1, max_length=6)
    reactions: list[Pitch] = Field(default_factory=list, max_length=6)


def serve():
    """Run Amplifier Agent with a bidirectional link to the user-scoped gallery tools."""
    import gallery_agent
    async def main():
        prepared = await gallery_agent.prepare()

        async def handle(reader, writer):
            async def send(value):
                writer.write(json.dumps(value).encode() + b"\n")
                await writer.drain()

            async def read():
                raw = await reader.readline()
                if not raw:
                    raise ConnectionError("Gallery disconnected")
                return json.loads(raw)

            async def call(name, args):
                await send({"tool": name, "arguments": args})
                return await read()

            try:
                async with asyncio.timeout(170):
                    context = await read()
                    reply = await gallery_agent.run(context, call, prepared)
                    await send({"reply": reply})
            except Exception as exc:
                print(f"Amplifier Agent turn failed: {type(exc).__name__}", flush=True)
            finally:
                writer.close()
                await writer.wait_closed()

        if WORKER.is_socket():
            WORKER.unlink()
        listener = await asyncio.start_unix_server(handle, WORKER, limit=4 * 1024 * 1024,
                                                   start_serving=False)
        WORKER.chmod(0o660)
        async with listener:
            await listener.serve_forever()

    asyncio.run(main())


if __name__ == "__main__":
    serve()
