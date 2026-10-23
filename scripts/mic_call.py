"""Talk to the AI receptionist through this PC's headset, with no Asterisk or PBX involved.

This tool plays Asterisk's part: it registers a call over FastAGI and streams audio over AudioSocket
to the running telephony service, so the real call flow runs end to end (Gemini, dashboard live view,
transcript, summary). Warm transfers can't ring a real phone here, so the AI will report that nobody
answered and offer to take a message.

Usage (backend + telephony running via scripts/run.sh or scripts/run.ps1):
    python -m scripts.mic_call [--tenant 1] [--echo-guard auto|on|off]
Needs `pip install sounddevice` (included in requirements-dev.txt). Headphones give the most realistic
call; on laptop speakers the mic is muted while the receptionist speaks (see EchoGuard).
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
TEST_CHANNEL = "Local/mic-test@keevah-mic"
_SET_VARIABLE = re.compile(r'^SET VARIABLE (\w+) "(.*)"$')
# Speaker-to-mic delay measured on a MacBook Air is ~0.1 s; the rest covers the room's echo.
ECHO_TAIL = 0.35


class EchoGuard:
    """Sends silence instead of the mic while Keevah is audible, plus a short tail.

    Laptop speakers feed Keevah's voice straight back into the built-in mic. Gemini takes that as the
    caller talking over it: it stops mid-sentence, transcribes the echo as random words ("Ciao", "R")
    and starts its answer again. Phones and headsets cancel this echo themselves. The trade-off: with
    the guard on you can't interrupt Keevah while it's speaking.
    """

    def __init__(self, tail: float = ECHO_TAIL) -> None:
        self.tail = tail
        self._audible_until = 0.0

    def played(self, has_audio: bool, now: float) -> None:
        if has_audio:
            self._audible_until = now + self.tail

    def filter(self, frame: bytes, now: float) -> bytes:
        return bytes(len(frame)) if now < self._audible_until else frame


def uses_speakers(output_device: str) -> bool:
    """Built-in speakers (echo) as opposed to headphones or a headset (no echo)."""
    name = output_device.lower()
    return "speaker" in name or "built-in output" in name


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

    def __init__(self, loop: asyncio.AbstractEventLoop, mic_frames: asyncio.Queue,
                 echo_guard: EchoGuard | None = None) -> None:
        import sounddevice as sd

        in_rate = int(sd.query_devices(kind="input")["default_samplerate"])
        out_rate = int(sd.query_devices(kind="output")["default_samplerate"])
        self._echo_guard = echo_guard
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
            if self._echo_guard is not None:
                frame = self._echo_guard.filter(frame, time.monotonic())
            self._loop.call_soon_threadsafe(_offer, self._mic_frames, frame)

    def _on_speaker(self, outdata, _frames, _time, _status) -> None:
        need = len(outdata)
        with self._lock:
            chunk = bytes(self._speaker[:need])
            del self._speaker[:need]
        if self._echo_guard is not None:
            self._echo_guard.played(bool(chunk), time.monotonic())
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


async def _run(tenant_id: int, caller_id: str, echo_guard_mode: str = "auto") -> int:
    import sounddevice as sd

    from backend.config import settings

    output_device = sd.query_devices(kind="output")["name"]
    guard_on = echo_guard_mode == "on" or (echo_guard_mode == "auto" and uses_speakers(output_device))
    try:
        call_uuid = await register_call(settings.fastagi_host, settings.fastagi_port,
                                        tenant_id=tenant_id, trunk=TEST_TRUNK, caller_id=caller_id)
    except OSError:
        print("Can't reach the telephony service. Start it first: ./scripts/run.sh", file=sys.stderr)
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

    print("Connected. The receptionist will greet you.")
    if guard_on:
        print(f"Playing through {output_device}: your mic is muted while Keevah speaks, so its own voice doesn't")
        print("reach it as an interruption. Wait for it to finish before you talk. With headphones you can")
        print("interrupt it like on a real phone (or force this with --echo-guard on/off).")
    print(f"Watch it live on the dashboard: {settings.backend_url}/")
    print("Press Enter to hang up.\n")
    with HeadsetAudio(loop, mic_frames, EchoGuard() if guard_on else None) as audio:
        ended_by = await stream_call(settings.audiosocket_host, settings.audiosocket_port, call_uuid,
                                     mic_frames, audio.play, stop)
    print(f"Call ended by {ended_by}. The transcript and AI summary appear under Call logs in a few seconds.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tenant", type=int, default=1, help="organisation ID from the dashboard (default 1)")
    parser.add_argument("--caller-id", default="mic-test", help="caller number shown in the dashboard")
    parser.add_argument("--echo-guard", choices=["auto", "on", "off"], default="auto",
                        help="mute the mic while Keevah speaks (auto: only when playing through laptop speakers)")
    args = parser.parse_args(argv)
    try:
        import sounddevice  # noqa: F401
    except ImportError:
        print("Install the audio package first:  pip install sounddevice", file=sys.stderr)
        return 1
    try:
        return asyncio.run(_run(args.tenant, args.caller_id, args.echo_guard))
    except KeyboardInterrupt:
        print("\nHung up.")
        return 0


if __name__ == "__main__":
    sys.exit(main())
