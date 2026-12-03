#!/usr/bin/env python3
"""Number the panes of the current Herdr tab and focus the one whose number you press.

A tmux display-panes for Herdr. Runs inside a Herdr plugin popup, uses only the
Python standard library, and supports Python 3.9+.

    python3 display_panes.py               # run inside the popup
    python3 display_panes.py --dump 120x40 # print the screen to stdout without reading keys
"""

from __future__ import annotations

import json
import os
import select
import socket
import sys
import unicodedata
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

# Keys used as pane numbers. q is left out because it cancels.
LABELS = "1234567890abcdefghijklmnoprstuvwxyz"

STYLE_ACTIVE = "1;31"  # focused pane: red, like tmux display-panes-active-colour
STYLE_OTHER = "1;34"  # other panes: blue
STYLE_PREVIEW = "2"  # pane content preview: dim

# Big digits: 3x5 bitmaps drawn twice as wide (6x5).
BIG_DIGITS = {
    "0": ["###", "#.#", "#.#", "#.#", "###"],
    "1": [".#.", "##.", ".#.", ".#.", "###"],
    "2": ["###", "..#", "###", "#..", "###"],
    "3": ["###", "..#", "###", "..#", "###"],
    "4": ["#.#", "#.#", "###", "..#", "..#"],
    "5": ["###", "#..", "###", "..#", "###"],
    "6": ["###", "#..", "###", "#.#", "###"],
    "7": ["###", "..#", "..#", "..#", "..#"],
    "8": ["###", "#.#", "###", "#.#", "###"],
    "9": ["###", "#.#", "###", "..#", "###"],
}
BIG_W, BIG_H = 6, 5


class HerdrError(Exception):
    pass


# ---------------------------------------------------------------- Herdr socket API


def call(method: str, params: Optional[dict] = None) -> dict:
    """Send one request line to the Herdr socket and return its result."""
    path = os.environ.get("HERDR_SOCKET_PATH")
    if not path:
        raise HerdrError("HERDR_SOCKET_PATH is not set. Run this inside Herdr.")
    request = {"id": "display-panes", "method": method, "params": params or {}}
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(3)
        sock.connect(path)
        sock.sendall((json.dumps(request) + "\n").encode())
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = sock.recv(65536)
            if not chunk:
                break
            buf += chunk
    response = json.loads(buf)
    if "error" in response:
        raise HerdrError(f"{method} failed: {response['error']}")
    return response["result"]


# ---------------------------------------------------------------- data


@dataclass
class Rect:
    x: int
    y: int
    width: int
    height: int

    @classmethod
    def from_json(cls, data: dict) -> "Rect":
        return cls(data["x"], data["y"], data["width"], data["height"])


@dataclass
class Pane:
    pane_id: str
    rect: Rect
    focused: bool
    key: str = ""
    name: str = ""
    preview: List[str] = field(default_factory=list)


def panes_from_layout(layout: dict) -> List[Pane]:
    """Take the panes from a pane.layout result and number them top to bottom, then left to right."""
    panes = [
        Pane(p["pane_id"], Rect.from_json(p["rect"]), bool(p.get("focused")))
        for p in layout.get("panes", [])
    ]
    panes.sort(key=lambda p: (p.rect.y, p.rect.x))
    for pane, key in zip(panes, LABELS):
        pane.key = key
    return [p for p in panes if p.key]


def pane_name(info: dict) -> str:
    """A recognizable pane name: manual label, then agent, then terminal title, then folder name."""
    for key in ("label", "agent", "terminal_title_stripped"):
        value = (info.get(key) or "").strip()
        if value:
            return value
    cwd = info.get("foreground_cwd") or info.get("cwd") or ""
    return os.path.basename(cwd.rstrip("/")) or cwd


def load_details(panes: List[Pane]) -> None:
    """Fill in names and screen previews. Failures are ignored so numbering still works."""
    for pane in panes:
        try:
            pane.name = pane_name(call("pane.get", {"pane_id": pane.pane_id})["pane"])
        except (HerdrError, OSError, KeyError, ValueError):
            pass
        try:
            read = call(
                "pane.read",
                {"pane_id": pane.pane_id, "source": "visible", "strip_ansi": True},
            )["read"]
            pane.preview = read.get("text", "").splitlines()
        except (HerdrError, OSError, KeyError, ValueError):
            pass


# ---------------------------------------------------------------- drawing


def char_width(ch: str) -> int:
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


class Canvas:
    """A grid of (char, style) cells. Wide characters (CJK) take two cells; the second one holds None."""

    def __init__(self, cols: int, rows: int) -> None:
        self.cols, self.rows = cols, rows
        self.cells: List[List[Tuple[Optional[str], str]]] = [
            [(" ", "") for _ in range(cols)] for _ in range(rows)
        ]

    def _clear_cell(self, x: int, y: int) -> None:
        """When half of a wide character is overwritten, blank out its other half."""
        row = self.cells[y]
        ch, style = row[x]
        if ch is None and x > 0:
            row[x - 1] = (" ", row[x - 1][1])
        elif ch is not None and x + 1 < self.cols and row[x + 1][0] is None and char_width(ch) == 2:
            row[x + 1] = (" ", style)

    def put(self, x: int, y: int, text: str, style: str = "", limit: Optional[int] = None) -> None:
        """Write text starting at (x, y), cut before column limit (exclusive)."""
        if not 0 <= y < self.rows:
            return
        end = self.cols if limit is None else min(limit, self.cols)
        for ch in text:
            if ch in "\t\r\n" or (ord(ch) < 32):
                ch = " "
            w = char_width(ch)
            if w == 0:
                continue
            if x + w > end:
                break
            if x >= 0:
                self._clear_cell(x, y)
                if w == 2:
                    self._clear_cell(x + 1, y)
                self.cells[y][x] = (ch, style)
                if w == 2:
                    self.cells[y][x + 1] = (None, style)
            x += w

    def fill(self, x0: int, y0: int, x1: int, y1: int, style: str = "") -> None:
        for y in range(max(0, y0), min(self.rows, y1)):
            self.put(x0, y, " " * max(0, x1 - x0), style, limit=x1)

    def plain_lines(self) -> List[str]:
        return ["".join(ch for ch, _ in row if ch is not None) for row in self.cells]

    def to_ansi(self) -> str:
        out = ["\x1b[H"]
        for y, row in enumerate(self.cells):
            current = None
            for ch, style in row:
                if ch is None:
                    continue
                if style != current:
                    out.append("\x1b[0m" + (f"\x1b[{style}m" if style else ""))
                    current = style
                out.append(ch)
            out.append("\x1b[0m")
            if y < self.rows - 1:
                out.append("\r\n")
        return "".join(out)


def scale_rect(rect: Rect, area: Rect, cols: int, rows: int) -> Tuple[int, int, int, int]:
    """Map tab-area coordinates onto a cols x rows screen. Returns (x0, y0, x1, y1), ends exclusive."""

    def sx(v: int) -> int:
        return round((v - area.x) * cols / max(1, area.width))

    def sy(v: int) -> int:
        return round((v - area.y) * rows / max(1, area.height))

    return sx(rect.x), sy(rect.y), sx(rect.x + rect.width), sy(rect.y + rect.height)


def draw_box(canvas: Canvas, x0: int, y0: int, x1: int, y1: int, style: str) -> None:
    w, h = x1 - x0, y1 - y0
    if w < 2 or h < 2:
        return
    canvas.put(x0, y0, "┌" + "─" * (w - 2) + "┐", style)
    canvas.put(x0, y1 - 1, "└" + "─" * (w - 2) + "┘", style)
    for y in range(y0 + 1, y1 - 1):
        canvas.put(x0, y, "│", style)
        canvas.put(x1 - 1, y, "│", style)


def draw_label(canvas: Canvas, key: str, x0: int, y0: int, x1: int, y1: int, style: str) -> None:
    """Draw the number in the middle of a box: big digits when they fit, else a single character."""
    w, h = x1 - x0, y1 - y0
    big = BIG_DIGITS.get(key)
    if big and w >= BIG_W + 2 and h >= BIG_H + 2:
        bx = x0 + (w - BIG_W) // 2
        by = y0 + (h - BIG_H) // 2
        canvas.fill(bx - 1, by - 1, bx + BIG_W + 1, by + BIG_H + 1)  # clear the preview around the number
        for dy, bits in enumerate(big):
            for dx, bit in enumerate(bits):
                if bit == "#":
                    canvas.put(bx + dx * 2, by + dy, "██", style)
    elif w >= 1 and h >= 1:
        cx, cy = x0 + (w - 1) // 2, y0 + (h - 1) // 2
        canvas.fill(cx - 1, cy, cx + 2, cy + 1)
        canvas.put(cx, cy, key, style)


def render(panes: List[Pane], area: Rect, cols: int, rows: int) -> Canvas:
    canvas = Canvas(cols, rows)
    for pane in panes:
        x0, y0, x1, y1 = scale_rect(pane.rect, area, cols, rows)
        style = STYLE_ACTIVE if pane.focused else STYLE_OTHER

        # Dim preview of the pane inside its border, keeping the bottom (latest output).
        inner_x0, inner_y0, inner_x1, inner_y1 = x0 + 1, y0 + 1, x1 - 1, y1 - 1
        inner_h = inner_y1 - inner_y0
        if inner_h > 0 and inner_x1 > inner_x0:
            lines = list(pane.preview)
            while lines and not lines[-1].strip():
                lines.pop()
            for i, line in enumerate(lines[-inner_h:]):
                canvas.put(inner_x0, inner_y0 + i, line, STYLE_PREVIEW, limit=inner_x1)

        draw_box(canvas, x0, y0, x1, y1, style)
        title = f" {pane.key} · {pane.name} " if pane.name else f" {pane.key} "
        canvas.put(x0 + 2, y0, title, style, limit=x1 - 2)
        draw_label(canvas, pane.key, inner_x0, inner_y0, inner_x1, inner_y1, style)

    return canvas


# ---------------------------------------------------------------- keys


def read_key(fd: int, timeout: float) -> Optional[str]:
    """Read one key. Escape sequences (arrow keys etc.) are dropped whole and reported as 'esc'."""
    ready, _, _ = select.select([fd], [], [], timeout)
    if not ready:
        return None
    data = os.read(fd, 1)
    if not data:
        return "eof"
    if data == b"\x1b":
        while select.select([fd], [], [], 0.02)[0]:
            if not os.read(fd, 64):
                break
        return "esc"
    if data == b"\x03":
        return "ctrl-c"
    return data.decode("utf-8", "ignore").lower()


def choose(panes: List[Pane], area: Rect) -> Optional[Pane]:
    """Draw the screen and wait for a key. Returns the chosen pane, or None when cancelled."""
    import termios
    import tty

    by_key: Dict[str, Pane] = {p.key: p for p in panes}
    fd = sys.stdin.fileno()
    saved = termios.tcgetattr(fd)
    out = sys.stdout
    try:
        tty.setraw(fd)
        out.write("\x1b[?1049h\x1b[?25l")  # alternate screen, hide cursor
        size = None
        while True:
            current = os.get_terminal_size(out.fileno())
            if current != size:  # redraw at start and whenever the popup is resized
                size = current
                out.write("\x1b[2J" + render(panes, area, size.columns, size.lines).to_ansi())
                out.flush()
            key = read_key(fd, 0.2)
            if key is None:
                continue
            if key in ("esc", "q", "ctrl-c", "eof"):
                return None
            if key in by_key:
                return by_key[key]
    finally:
        out.write("\x1b[0m\x1b[?25h\x1b[?1049l")
        out.flush()
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)


def wait_any_key() -> None:
    """Keep the popup open until a key is pressed so the error can be read."""
    import termios
    import tty

    fd = sys.stdin.fileno()
    saved = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        os.read(fd, 1)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)


# ---------------------------------------------------------------- main


def load() -> Tuple[List[Pane], Rect]:
    layout = call("pane.layout")["layout"]
    panes = panes_from_layout(layout)
    load_details(panes)
    return panes, Rect.from_json(layout["area"])


def main(argv: List[str]) -> int:
    if len(argv) >= 2 and argv[0] == "--dump":
        cols, rows = (int(v) for v in argv[1].lower().split("x"))
        panes, area = load()
        print("\n".join(render(panes, area, cols, rows).plain_lines()))
        return 0

    try:
        panes, area = load()
        if not panes:
            raise HerdrError("No panes found in the current tab.")
        target = choose(panes, area)
        if target is not None and not target.focused:
            call("pane.focus", {"pane_id": target.pane_id})
        return 0
    except (HerdrError, OSError, ValueError, KeyError) as exc:
        sys.stdout.write(f"\r\ndisplay-panes: {exc}\r\n\r\nPress any key to close.")
        sys.stdout.flush()
        if sys.stdin.isatty():
            wait_any_key()
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
