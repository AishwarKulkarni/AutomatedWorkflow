"""Abstract OS driver interface forming Notch's platform seam (ADR-0002)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    w: int
    h: int


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    pid: int
    exe_path: str
    exe_name: str
    title: str
    bounds: Rect


def same_window(left: WindowInfo, right: WindowInfo) -> bool:
    """Compare target identity and geometry, allowing dynamic window captions."""
    return (left.hwnd == right.hwnd and left.pid == right.pid
            and left.exe_path.casefold() == right.exe_path.casefold()
            and left.bounds == right.bounds)


@dataclass(frozen=True)
class ScreenFrame:
    width: int
    height: int
    rgb: bytes  # Row-major 24-bit RGB bytes (width * height * 3)

    def crop_patch(self, cx: int, cy: int, pw: int = 240, ph: int = 108) -> bytes:
        """Return a clamped RGB patch crop centered around pixel (cx, cy)."""
        if self.width <= 0 or self.height <= 0 or not self.rgb:
            return b""
        x0 = max(0, min(self.width - pw, cx - pw // 2))
        y0 = max(0, min(self.height - ph, cy - ph // 2))
        x1 = min(self.width, x0 + pw)
        y1 = min(self.height, y0 + ph)
        stride = self.width * 3
        out = bytearray()
        for row in range(y0, y1):
            start = row * stride + x0 * 3
            end = row * stride + x1 * 3
            out.extend(self.rgb[start:end])
        return bytes(out)


@dataclass(frozen=True)
class UiaControl:
    """Opaque, sanitized foreground accessibility control."""

    control_id: str  # 64-hex SHA-256 opaque ID
    role: str
    name: str
    x: int  # normalized 0..1000
    y: int
    w: int
    h: int

    @property
    def cx(self) -> int:
        return self.x + self.w // 2

    @property
    def cy(self) -> int:
        return self.y + self.h // 2


@dataclass(frozen=True)
class UserInputState:
    mouse_down: bool = False
    key_down: bool = False


@dataclass(frozen=True)
class InvokeResult:
    ok: bool
    ambiguous: bool = False
    error: str = ""


@dataclass(frozen=True)
class OpenResult:
    ok: bool
    target: str
    error: str = ""


class OSDriver(ABC):
    """Abstract platform driver. Core logic depends solely on this interface."""

    @abstractmethod
    def foreground_window(self) -> WindowInfo: ...

    @abstractmethod
    def screen_size(self) -> tuple[int, int]: ...

    @abstractmethod
    def capture_screen(self) -> ScreenFrame: ...

    @abstractmethod
    def cursor_pos(self) -> tuple[int, int]: ...

    @abstractmethod
    def set_cursor_pos(self, x: int, y: int) -> None: ...

    @abstractmethod
    def mouse_move(self, x: int, y: int) -> None: ...

    @abstractmethod
    def mouse_click(self, button: str = "left", clicks: int = 1) -> None: ...

    @abstractmethod
    def mouse_scroll(self, dy: int) -> None: ...

    @abstractmethod
    def send_key_chord(self, modifiers: tuple[str, ...], key: str) -> None: ...

    @abstractmethod
    def type_text(self, text: str) -> None: ...

    @abstractmethod
    def pin_cursor(self, rect: Rect | None) -> None: ...

    @abstractmethod
    def poll_user_input(self) -> UserInputState: ...

    @abstractmethod
    def list_controls(self, hwnd: int) -> list[UiaControl]: ...

    @abstractmethod
    def invoke_control(self, control_id: str) -> InvokeResult: ...

    @abstractmethod
    def open_target(self, target: str) -> OpenResult: ...
