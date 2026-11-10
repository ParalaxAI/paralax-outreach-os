"""No source file may contain a stray control character.

Example: a shell heredoc can turn the two characters `\\b` (a regex word boundary) into byte 0x08, which
silently makes a pattern never match."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ALLOWED = {9, 10, 13}  # tab, newline, carriage return


def test_no_control_characters_in_source() -> None:
    bad = []
    for folder in ("src", "tests", "scripts"):
        for path in (ROOT / folder).rglob("*"):
            text_file = path.suffix in {".py", ".yaml", ".yml", ".html", ".md", ".js", ".css"}
            if not text_file or not path.is_file():
                continue
            data = path.read_bytes()
            for i, byte in enumerate(data):
                if byte < 32 and byte not in ALLOWED:
                    line = data[:i].count(b"\n") + 1
                    bad.append(f"{path.relative_to(ROOT)}:{line} (0x{byte:02x})")
                    break
    assert bad == [], "control characters found: " + ", ".join(bad)
