"""Deterministic fake OSDriver and synthetic frames for offline pytest suites."""

from __future__ import annotations

from dataclasses import dataclass, field

from drivers.base import (
    InvokeResult,
    OSDriver,
    OpenResult,
    Rect,
    ScreenFrame,
    UiaControl,
    UserInputState,
    WindowInfo,
)


def make_solid_frame(width: int = 320, height: int = 180, color: tuple[int, int, int] = (30, 40, 50)) -> ScreenFrame:
    r, g, b = color
    return ScreenFrame(width=width, height=height, rgb=bytes([r, g, b]) * (width * height))


@dataclass
class FakeDriver(OSDriver):
    window: WindowInfo = field(
        default_factory=lambda: WindowInfo(
            hwnd=1001,
            pid=4242,
            exe_path=r"C:\Windows\System32\notepad.exe",
            exe_name="notepad.exe",
            title="Untitled - Notepad",
            bounds=Rect(0, 0, 1280, 720),
        )
    )
    frame: ScreenFrame = field(default_factory=make_solid_frame)
    size: tuple[int, int] = (1280, 720)
    cursor: tuple[int, int] = (400, 300)
    input_state: UserInputState = field(default_factory=UserInputState)
    controls: list[UiaControl] = field(default_factory=list)
    events: list[tuple] = field(default_factory=list)
    pinned_rect: Rect | None = None
    invoke_result: InvokeResult = field(default_factory=lambda: InvokeResult(ok=True))

    def foreground_window(self) -> WindowInfo:
        return self.window

    def screen_size(self) -> tuple[int, int]:
        return self.size

    def capture_screen(self) -> ScreenFrame:
        return self.frame

    def cursor_pos(self) -> tuple[int, int]:
        return self.cursor

    def set_cursor_pos(self, x: int, y: int) -> None:
        self.cursor = (x, y)
        self.events.append(("set_cursor", x, y))

    def mouse_move(self, x: int, y: int) -> None:
        self.set_cursor_pos(x, y)

    def mouse_click(self, button: str = "left", clicks: int = 1) -> None:
        self.events.append(("click", button, clicks))

    def mouse_scroll(self, dy: int) -> None:
        self.events.append(("scroll", dy))

    def send_key_chord(self, modifiers: tuple[str, ...], key: str) -> None:
        self.events.append(("press", modifiers, key))

    def type_text(self, text: str) -> None:
        self.events.append(("type", text))

    def pin_cursor(self, rect: Rect | None) -> None:
        self.pinned_rect = rect
        self.events.append(("pin", rect))

    def poll_user_input(self) -> UserInputState:
        return self.input_state

    def list_controls(self, hwnd: int) -> list[UiaControl]:
        return list(self.controls)

    def invoke_control(self, control_id: str) -> InvokeResult:
        self.events.append(("invoke", control_id))
        return self.invoke_result

    def open_target(self, target: str) -> OpenResult:
        self.events.append(("open", target))
        return OpenResult(ok=True, target=target)
