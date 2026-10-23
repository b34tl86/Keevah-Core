"""Talk to the AI receptionist through this PC's headset, with no Asterisk or PBX involved.

This tool plays Asterisk's part: it registers a call over FastAGI and streams audio over AudioSocket
to the running telephony service, so the real call flow runs end to end (Gemini, dashboard live view,
transcript, summary). Warm transfers can't ring a real phone here, so the AI will report that nobody
answered and offer to take a message.

Usage (backend + telephony running via scripts/run.ps1):
    python -m scripts.mic_call [--tenant 1]
Needs `pip install sounddevice` (included in requirements-dev.txt). Use a headset to avoid echo.
"""
import argparse
import asyncio
import re
import sys
import threading
import time
import uuid
from collections.abc import Callable

from telephony.audio import ASTERISK_RATE, FRAME_BYTES, Resampler
from telephony.audiosocket import KIND_AUDIO, KIND_HANGUP, KIND_UUID, encode_frame, read_frame

TEST_TRUNK = "mic-test"
TEST_CHANNEL = "Local/mic-test@nextgen-mic"
_SET_VARIABLE = re.compile(r'^SET VARIABLE (\w+) "(.*)"$')


async def register_call(host: str, port: int, *, tenant_id: int, trunk: str, caller_id: str) -> str | None:
    """Send an AGI environment like Asterisk does; returns the CALL_UUID the service assigns."""
    reader, writer = await asyncio.open_connection(host, port)
    env = {
        "agi_network": "yes", "agi_request": f"agi://{host}:{port}/session", "agi_channel": TEST_CHANNEL,
        "agi_callerid": caller_id, "agi_calleridname": "Microphone test", "agi_uniqueid": f"{time.time():.3f}",
        "agi_arg_1": str(tenant_id), "agi_arg_2": trunk,
    }
    writer.write(("".join(f"{k}: {v}\n" for k, v in env.items()) + "\n").encode())
    await writer.drain()
    variables: dict[str, str] = {}
    while line := await asyncio.wait_for(reader.readline(), 15):
        match = _SET_VARIABLE.match(line.decode("utf-8", "replace").strip())
        if match:
            variables[match[1]] = match[2]
        writer.write(b"200 result=1\n")
        await writer.drain()
    writer.close()
    return variables.get("CALL_UUID")


async def stream_call(host: str, port: int, call_uuid: str, mic_frames: asyncio.Queue,
                      play: Callable[[bytes], None], stop: asyncio.Event) -> str:
    """Bridge mic frames out and AI audio in until either side hangs up. Returns who ended it."""
    reader, writer = await asyncio.open_connection(host, port)
    writer.write(encode_frame(KIND_UUID, uuid.UUID(call_uuid).bytes))
    await writer.drain()

    async def send_mic() -> None:
        while True:
            writer.write(encode_frame(KIND_AUDIO, await mic_frames.get()))
            await writer.drain()

    async def receive() -> None:
        while (frame := await read_frame(reader)) is not None:
            kind, payload = frame
            if kind == KIND_AUDIO:
                play(payload)
            elif kind == KIND_HANGUP:
                return

    sender = asyncio.create_task(send_mic())
    receiver = asyncio.create_task(receive())
    stopper = asyncio.create_task(stop.wait())
    try:
        await asyncio.wait({receiver, stopper}, return_when=asyncio.FIRST_COMPLETED)
        if receiver.done():
            return "receptionist"
        writer.write(encode_frame(KIND_HANGUP))
        await writer.drain()
        await asyncio.wait({receiver}, timeout=10)
        return "you"
    finally:
        for task in (sender, receiver, stopper):
            task.cancel()
        writer.close()


def _offer(queue: asyncio.Queue, frame: bytes) -> None:
    if not queue.full():
        queue.put_nowait(frame)


class HeadsetAudio:
    """Default input/output device, converted to and from 8 kHz phone audio."""

    def __init__(self, loop: asyncio.AbstractEventLoop, mic_frames: asyncio.Queue) -> None:
        import sounddevice as sd

        in_rate = int(sd.query_devices(kind="input")["default_samplerate"])
        out_rate = int(sd.query_devices(kind="output")["default_samplerate"])
        self._to_phone = Resampler(in_rate, ASTERISK_RATE)
        self._from_phone = Resampler(ASTERISK_RATE, out_rate)
        self._loop, self._mic_frames = loop, mic_frames
        self._pending = bytearray()
        self._speaker = bytearray()
        self._lock = threading.Lock()
        self.input = sd.RawInputStream(samplerate=in_rate, channels=1, dtype="int16",
                                       blocksize=in_rate // 50, callback=self._on_mic)
        self.output = sd.RawOutputStream(samplerate=out_rate, channels=1, dtype="int16",
                                         blocksize=out_rate // 50, callback=self._on_speaker)

    def _on_mic(self, indata, _frames, _time, _status) -> None:
        self._pending.extend(self._to_phone.convert(bytes(indata)))
        while len(self._pending) >= FRAME_BYTES:
            frame = bytes(self._pending[:FRAME_BYTES])
            del self._pending[:FRAME_BYTES]
            self._loop.call_soon_threadsafe(_offer, self._mic_frames, frame)

    def _on_speaker(self, outdata, _frames, _time, _status) -> None:
        need = len(outdata)
        with self._lock:
            chunk = bytes(self._speaker[:need])
            del self._speaker[:need]
        outdata[:] = chunk.ljust(need, b"\x00")

    def play(self, pcm_8k: bytes) -> None:
        converted = self._from_phone.convert(pcm_8k)
        with self._lock:
            self._speaker.extend(converted)

    def __enter__(self) -> "HeadsetAudio":
        self.input.start()
        self.output.start()
        return self

    def __exit__(self, *_exc) -> None:
        for stream in (self.input, self.output):
            stream.stop()
            stream.close()


async def _run(tenant_id: int, caller_id: str) -> int:
    from backend.config import settings

    try:
        call_uuid = await register_call(settings.fastagi_host, settings.fastagi_port,
                                        tenant_id=tenant_id, trunk=TEST_TRUNK, caller_id=caller_id)
    except OSError:
        print("Can't reach the telephony service. Start it first: scripts\\run.ps1", file=sys.stderr)
        return 1
    if not call_uuid:
        print(f"The telephony service refused the call. Does organisation {tenant_id} exist and is it active?",
              file=sys.stderr)
        return 1

    loop = asyncio.get_running_loop()
    mic_frames: asyncio.Queue = asyncio.Queue(maxsize=50)
    stop = asyncio.Event()
    # Enter hangs up; a daemon thread so a call the AI ends doesn't wait for a key press.
    threading.Thread(target=lambda: (sys.stdin.readline(), loop.call_soon_threadsafe(stop.set)), daemon=True).start()

    print("Connected. Speak into your headset; the receptionist will greet you.")
    print(f"Watch it live on the dashboard: {settings.backend_url}/")
    print("Press Enter to hang up.\n")
    with HeadsetAudio(loop, mic_frames) as audio:
        ended_by = await stream_call(settings.audiosocket_host, settings.audiosocket_port, call_uuid,
                                     mic_frames, audio.play, stop)
    print(f"Call ended by {ended_by}. The transcript and AI summary appear under Call logs in a few seconds.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tenant", type=int, default=1, help="organisation ID from the dashboard (default 1)")
    parser.add_argument("--caller-id", default="mic-test", help="caller number shown in the dashboard")
    args = parser.parse_args(argv)
    try:
        import sounddevice  # noqa: F401
    except ImportError:
        print("Install the audio package first:  pip install sounddevice", file=sys.stderr)
        return 1
    try:
        return asyncio.run(_run(args.tenant, args.caller_id))
    except KeyboardInterrupt:
        print("\nHung up.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
