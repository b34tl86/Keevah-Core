"""Call recording (#32): the Keeva part of a call, caller on the left and Keeva on the right, encoded as Opus by an ffmpeg
child as the call goes, so the audio is never held as raw PCM for long.

A recording must never delay, fail or change a call. Nothing here raises out of the class, and feeding audio never
waits: a side that falls behind, or an encoder that stalls, loses audio instead. Whatever goes wrong is kept in
`failure`, the reason the call log shows for "Not recorded"."""
import asyncio
import logging
from contextlib import suppress

import numpy as np

from telephony.audio import ASTERISK_RATE, FRAME_BYTES, FRAME_MS

log = logging.getLogger(__name__)

NOT_INSTALLED = "ffmpeg is not installed"
FAILED = "the recording failed"
FRAMES_PER_SECOND = 1000 // FRAME_MS  # 50
SIDE_FRAMES = 25  # up to half a second of one side waiting to be mixed; older audio is dropped
# Until the encoder runs, up to five seconds of each side are kept for it (a slow start must not clip the notice, the
# recording's first words); they go into the encoder's queue as it starts, and the bound above applies from then on.
STARTUP_FRAMES = 250
QUEUE_FRAMES = 250  # up to five seconds of the mix waiting for the encoder; older audio is dropped
SILENCE = bytes(FRAME_BYTES)


def ffmpeg_command(ffmpeg_path: str) -> list[str]:
    """8 kHz 16-bit stereo PCM in, Ogg Opus out. Not 16 kb/s: libopus folds a stereo stream that thin into mono, and the
    caller and Keeva would land on both channels. 24 kb/s in VoIP mode keeps them apart (less than 1% of one side
    leaks into the other) and, speech being variable, takes about 14 kb/s."""
    return [ffmpeg_path, "-f", "s16le", "-ar", str(ASTERISK_RATE), "-ac", "2", "-i", "pipe:0",
            "-c:a", "libopus", "-b:a", "24k", "-application", "voip", "-f", "ogg", "pipe:1"]


def stereo(left: bytes, right: bytes) -> bytes:
    """Two 20 ms mono frames as one interleaved stereo frame."""
    mix = np.empty((FRAME_BYTES // 2, 2), "<i2")
    mix[:, 0] = np.frombuffer(left, "<i2")
    mix[:, 1] = np.frombuffer(right, "<i2")
    return mix.tobytes()


class Recorder:
    def __init__(self, ffmpeg_path: str | None, *, max_seconds: int = 7200, tick: float = FRAME_MS / 1000,
                 finish_timeout: float = 10.0) -> None:
        """ffmpeg_path: None when ffmpeg isn't installed (nothing is recorded). max_seconds: the longest recording; it
        stops there and keeps what it has (`truncated`). tick: how often a frame of the mix is made (20 ms; tests make
        it faster). finish_timeout: how long finish() waits for the encoder before giving the recording up."""
        self.ffmpeg_path = ffmpeg_path
        self.max_frames = max(0, int(max_seconds)) * FRAMES_PER_SECOND
        self.tick = tick
        self.finish_timeout = finish_timeout
        self.failure: str | None = None
        self.truncated = False
        self._frames = 0  # frames of the mix made so far
        self._caller = bytearray()
        self._keeva = bytearray()
        self._queue: asyncio.Queue[bytes | None] | None = None
        self._out = bytearray()
        self._proc: asyncio.subprocess.Process | None = None
        self._tasks: list[asyncio.Task] = []
        self._accepting = False  # audio is taken from start() until the end, the limit or a failure
        self._started = False
        self._result: bytes | None = None
        self._finished = False

    @property
    def seconds(self) -> int:
        return self._frames // FRAMES_PER_SECOND

    # ------------------------------------------------------------ the call's side

    async def start(self) -> None:
        """Start the encoder. Never raises: a missing ffmpeg, or one that won't start, is a `failure`."""
        try:
            if self._started or self.failure:
                return
            self._started = True
            if not self.ffmpeg_path:
                self.failure = NOT_INSTALLED
                return
            self._accepting = True  # audio fed while the encoder starts is kept for it
            self._proc = await asyncio.create_subprocess_exec(
                *ffmpeg_command(self.ffmpeg_path), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL)
            if not self._accepting:  # discarded meanwhile
                self._kill()
                return
            self._queue = asyncio.Queue(QUEUE_FRAMES)
            # What was fed while it started, mixed for it now (the queue holds as much as STARTUP_FRAMES).
            while self._accepting and (len(self._caller) >= FRAME_BYTES or len(self._keeva) >= FRAME_BYTES):
                frame = self._next_frame()
                if frame is None:
                    break
                self._enqueue(frame)
            self._tasks = [asyncio.create_task(self._mix(), name="recording-mix"),
                           asyncio.create_task(self._write(), name="recording-write"),
                           asyncio.create_task(self._read(), name="recording-read")]
        except Exception:
            log.warning("The call's recording couldn't start", exc_info=True)
            self._fail(FAILED)

    def feed_caller(self, pcm_8k: bytes) -> None:
        """The caller's audio as it arrives (8 kHz, 16-bit). Never waits; never raises."""
        self._feed(self._caller, pcm_8k)

    def feed_keeva(self, pcm_8k: bytes) -> None:
        """What the caller hears as it is sent (8 kHz, 16-bit). Never waits; never raises."""
        self._feed(self._keeva, pcm_8k)

    def discard(self, reason: str) -> None:
        """Stop and throw everything away; `reason` is why (the first reason given stays)."""
        try:
            self._fail(reason)
        except Exception:
            log.warning("The call's recording couldn't be discarded cleanly", exc_info=True)

    async def finish(self) -> bytes | None:
        """The encoded recording (Ogg Opus), or None if it was discarded or failed. Never raises (a cancellation
        aside, which still ends the encoder); never takes much longer than finish_timeout."""
        if self._finished:
            return self._result
        self._finished = True
        try:
            self._result = await self._finish()
        except asyncio.CancelledError:
            self._fail(FAILED)
            raise
        except Exception:
            log.warning("The call's recording couldn't be finished", exc_info=True)
            self._fail(FAILED)
            self._result = None
        finally:
            self._kill()
        await self._reap()
        return self._result

    # ------------------------------------------------------------ inside

    def _feed(self, side: bytearray, pcm: bytes) -> None:
        try:
            if not self._accepting or not pcm:
                return
            side.extend(pcm[:len(pcm) & ~1])  # whole 16-bit samples only, so the two sides stay aligned
            excess = len(side) - (SIDE_FRAMES if self._queue is not None else STARTUP_FRAMES) * FRAME_BYTES
            if excess > 0:
                del side[:excess + (-excess % FRAME_BYTES)]  # whole frames, so the samples stay aligned
        except Exception:
            pass  # a lost frame, never a call that stops

    def _next_frame(self) -> bytes | None:
        """One frame of the mix: each side's next 20 ms, silence for a quiet one. None at the limit."""
        if self._frames >= self.max_frames:
            if not self.truncated:
                self.truncated = True
                log.info("The call's recording reached its limit of %s s; the rest isn't recorded", self.seconds)
            self._accepting = False
            return None
        left = bytes(self._caller[:FRAME_BYTES]).ljust(FRAME_BYTES, b"\x00")
        right = bytes(self._keeva[:FRAME_BYTES]).ljust(FRAME_BYTES, b"\x00")
        del self._caller[:FRAME_BYTES], self._keeva[:FRAME_BYTES]
        self._frames += 1
        return stereo(left, right)

    def _enqueue(self, chunk: bytes | None) -> None:
        """Into the encoder's queue without waiting: when it's full, the oldest audio goes."""
        queue = self._queue
        if queue is None:
            return
        while True:
            try:
                queue.put_nowait(chunk)
                return
            except asyncio.QueueFull:
                with suppress(asyncio.QueueEmpty):
                    queue.get_nowait()

    async def _mix(self) -> None:
        loop = asyncio.get_running_loop()
        next_tick = loop.time()
        try:
            while self._accepting:
                next_tick += self.tick
                delay = next_tick - loop.time()
                if delay < -0.1:
                    next_tick, delay = loop.time(), 0.0  # fell behind: carry on from now
                await asyncio.sleep(max(0.0, delay))
                frame = self._next_frame()
                if frame is None:
                    return
                self._enqueue(frame)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.warning("The call's recording stopped mixing", exc_info=True)
            self._fail(FAILED)

    async def _write(self) -> None:
        try:
            while True:
                chunk = await self._queue.get()
                if chunk is None:
                    break
                self._proc.stdin.write(chunk)
                await self._proc.stdin.drain()
            self._proc.stdin.close()
        except asyncio.CancelledError:
            raise
        except Exception:
            if self.failure is None:
                log.warning("The call's recording encoder stopped taking audio", exc_info=True)
            self._fail(FAILED)

    async def _read(self) -> None:
        try:
            while chunk := await self._proc.stdout.read(65536):
                self._out.extend(chunk)
        except asyncio.CancelledError:
            raise
        except Exception:
            self._fail(FAILED)

    async def _finish(self) -> bytes | None:
        if self._proc is None or self.failure is not None:
            return None
        mixer, writer, reader = self._tasks
        mixer.cancel()
        await asyncio.wait({mixer})  # never raises: its outcome doesn't matter now
        # What is still waiting on either side goes in, then the end of the audio.
        while self._accepting and (self._caller or self._keeva):
            frame = self._next_frame()
            if frame is None:
                break
            self._enqueue(frame)
        self._accepting = False
        self._enqueue(None)
        exited = asyncio.create_task(self._proc.wait(), name="recording-exit")
        self._tasks.append(exited)
        # asyncio.wait, not gather: one of them failing or being cancelled must never come out of here.
        _, pending = await asyncio.wait({writer, reader, exited}, timeout=self.finish_timeout)
        if pending:
            log.warning("The call's recording encoder didn't finish in time; the recording is given up")
            self._fail(FAILED)
            return None
        if self.failure is not None or self._proc.returncode != 0 or not self._out:
            self._fail(FAILED)
            return None
        return bytes(self._out)

    def _fail(self, reason: str) -> None:
        """No more audio; the encoder and what it made are thrown away. The first reason stays."""
        self.failure = self.failure or reason
        self._accepting = False
        self._caller.clear()
        self._keeva.clear()
        self._out.clear()
        for task in self._tasks:
            task.cancel()
        self._kill()

    async def _reap(self) -> None:
        """Wait a moment for a killed encoder to exit, so none is left behind. Never raises but a cancellation."""
        proc = self._proc
        if proc is not None and proc.returncode is None:
            try:
                await asyncio.wait_for(proc.wait(), 2.0)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.warning("The call's recording encoder hasn't exited")

    def _kill(self) -> None:
        proc = self._proc
        if proc is not None and proc.returncode is None:
            with suppress(ProcessLookupError, OSError):
                proc.kill()
