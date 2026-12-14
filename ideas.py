"""Pitch short reactions, then match them to local footage. Never trust model times or paths."""
import json
import os
import socket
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
        prepared=await gallery_agent.prepare()
        if WORKER.is_socket():
            WORKER.unlink()
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
            listener.bind(str(WORKER))
            WORKER.chmod(0o660)
            listener.listen(2)
            while True:
                client,_=await asyncio.to_thread(listener.accept)
                with client:
                    client.settimeout(180)
                    stream=client.makefile("rwb")
                    def send(value):
                        stream.write(json.dumps(value).encode()+b"\n");stream.flush()
                    def read():
                        raw=stream.readline(262144)
                        if not raw:raise RuntimeError("Gallery disconnected")
                        return json.loads(raw)
                    try:
                        context=await asyncio.to_thread(read)
                        async def call(name,args):
                            send({"tool":name,"arguments":args})
                            result=await asyncio.to_thread(read)
                            return result
                        reply=await asyncio.wait_for(gallery_agent.run(context,call,prepared),timeout=170)
                        send({"reply":reply})
                    except Exception:
                        print("Amplifier Agent turn failed.",flush=True)
    import asyncio
    asyncio.run(main())


if __name__ == "__main__":
    serve()
