"""20 ms Int16 PCM microphone capture (16 kHz / 24 kHz) with stall watchdog."""

from __future__ import annotations

import threading
import queue
import time
from typing import Callable

from core.diagnostics import event

BLOCK_MS = 20
DEFAULT_SAMPLE_RATE = 16_000
STALL_WATCHDOG_S = 5.0


def block_samples(sample_rate: int = DEFAULT_SAMPLE_RATE) -> int:
    return (sample_rate * BLOCK_MS) // 1000


class MicCapture:
    """Streams mono 20 ms Int16 PCM frames using sounddevice (or fake source in tests)."""

    def __init__(
        self,
        on_frame: Callable[[bytes], None],
        *,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        on_stall: Callable[[], None] | None = None,
    ) -> None:
        self.sample_rate = sample_rate
        self.frame_samples = block_samples(sample_rate)
        self._on_frame = on_frame
        self._on_stall = on_stall
        self._stream = None
        self._running = False
        self._last_frame_at = 0.0
        self._watchdog: threading.Thread | None = None
        self._frames = queue.Queue(maxsize=250)
        self._overflow = False
        self._failure_reason = ""
        self._processor = None

    @property
    def is_running(self) -> bool:
        return self._running

    def start(self) -> bool:
        if self._running:
            return True
        try:
            import sounddevice as sd  # type: ignore[import-untyped]
        except Exception:
            return False

        def _cb(indata, _frames, _time_info, _status) -> None:
            if not self._running:
                return
            self._last_frame_at = time.monotonic()
            try:
                self._frames.put_nowait(bytes(indata))
            except queue.Full:
                self._overflow = True
                self._failure_reason = "queue_overflow"

        try:
            self._stream = sd.RawInputStream(
                samplerate=self.sample_rate,
                blocksize=self.frame_samples,
                channels=1,
                dtype="int16",
                callback=_cb,
            )
            self._running = True
            self._overflow = False
            self._failure_reason = ""
            self._frames = queue.Queue(maxsize=250)
            self._last_frame_at = time.monotonic()
            self._processor = threading.Thread(target=self._process_frames, args=(self._frames,), daemon=True)
            self._processor.start()
            self._stream.start()
            self._watchdog = threading.Thread(target=self._watch_stall, args=(self._frames,), daemon=True)
            self._watchdog.start()
            return True
        except Exception:
            self.stop()
            return False

    def _process_frames(self, frames):
        while self._running and frames is self._frames:
            try:
                pcm = frames.get(timeout=.1)
            except queue.Empty:
                continue
            if self._running and frames is self._frames:
                try:
                    self._on_frame(pcm)
                except Exception:
                    self._overflow = True
                    self._failure_reason = "frame_processor_error"
                    return

    def _watch_stall(self, frames) -> None:
        while self._running and frames is self._frames:
            time.sleep(0.5)
            if self._running and frames is self._frames and (self._overflow or (time.monotonic() - self._last_frame_at) > STALL_WATCHDOG_S):
                event("voice", "capture_stalled", reason=self._failure_reason or "no_frames")
                self.stop()
                if self._on_stall is not None:
                    self._on_stall()
                return

    def stop(self) -> None:
        self._running = False
        self._frames = queue.Queue(maxsize=250)
        stream = self._stream
        self._stream = None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
