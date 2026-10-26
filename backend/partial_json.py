"""Closed top-level strings from a JSON object that is still arriving.

The analysis form is one object. A cell can be shown when its string has a
closing quote, while a later field is still being written.
"""


class _Scan:
    def __init__(self, raw: str) -> None:
        self.raw = raw
        self.i = 0
        self.n = len(raw)

    def peek(self) -> str:
        return self.raw[self.i] if self.i < self.n else ""

    def skip_ws(self) -> None:
        while self.i < self.n and self.raw[self.i] in " \t\r\n":
            self.i += 1


def completed_top_level_strings(payload: str) -> dict[str, str]:
    """Return top-level string fields whose closing quote is already present."""
    text = _strip_fence(payload.lstrip())
    scan = _Scan(text)
    scan.skip_ws()
    if scan.peek() != "{":
        return {}
    scan.i += 1
    found: dict[str, str] = {}
    while True:
        scan.skip_ws()
        if scan.peek() in {"", "}"}:
            return found
        if scan.peek() == ",":
            scan.i += 1
            continue
        key = _read_string(scan)
        if key is None:
            return found
        scan.skip_ws()
        if scan.peek() != ":":
            return found
        scan.i += 1
        scan.skip_ws()
        if scan.peek() == '"':
            value = _read_string(scan)
            if value is None:
                return found
            found[key] = value
            continue
        if not _skip_value(scan):
            return found


def _strip_fence(text: str) -> str:
    if not text.startswith("```"):
        return text
    newline = text.find("\n")
    if newline == -1:
        return ""
    return text[newline + 1 :]


def _read_string(scan: _Scan) -> str | None:
    if scan.peek() != '"':
        return None
    scan.i += 1
    chars: list[str] = []
    while scan.i < scan.n:
        char = scan.raw[scan.i]
        scan.i += 1
        if char == '"':
            return "".join(chars)
        if char != "\\":
            chars.append(char)
            continue
        if scan.i >= scan.n:
            return None
        escaped = scan.raw[scan.i]
        scan.i += 1
        simple = {
            '"': '"',
            "\\": "\\",
            "/": "/",
            "b": "\b",
            "f": "\f",
            "n": "\n",
            "r": "\r",
            "t": "\t",
        }
        if escaped in simple:
            chars.append(simple[escaped])
            continue
        if escaped != "u":
            return None
        digits = scan.raw[scan.i : scan.i + 4]
        if len(digits) < 4 or any(item not in "0123456789abcdefABCDEF" for item in digits):
            return None
        scan.i += 4
        chars.append(chr(int(digits, 16)))
    return None


def _skip_value(scan: _Scan) -> bool:
    if scan.peek() in "{[":
        return _skip_container(scan)
    if scan.peek() == '"':
        return _read_string(scan) is not None
    start = scan.i
    while scan.i < scan.n and scan.raw[scan.i] not in ",}] \t\r\n":
        scan.i += 1
    # A number or literal cut off by the end of the buffer is not finished.
    return scan.i > start and scan.i < scan.n


def _skip_container(scan: _Scan) -> bool:
    opener = scan.peek()
    if opener not in "{[":
        return False
    scan.i += 1
    stack = ["}" if opener == "{" else "]"]
    while scan.i < scan.n and stack:
        char = scan.raw[scan.i]
        if char == '"':
            if _read_string(scan) is None:
                return False
            continue
        scan.i += 1
        if char == "{":
            stack.append("}")
        elif char == "[":
            stack.append("]")
        elif char == stack[-1]:
            stack.pop()
        elif char in "}]":
            return False
    return not stack


def streaming_top_level_string(payload: str, field: str) -> str | None:
    """Decode the available prefix of one top-level JSON string, including split escapes."""
    scan = _Scan(_strip_fence(payload.lstrip()))
    scan.skip_ws()
    if scan.peek() != "{":
        return None
    scan.i += 1
    while True:
        scan.skip_ws()
        if scan.peek() in {"", "}"}:
            return None
        if scan.peek() == ",":
            scan.i += 1
            continue
        key = _read_string(scan)
        if key is None:
            return None
        scan.skip_ws()
        if scan.peek() != ":":
            return None
        scan.i += 1
        scan.skip_ws()
        if key == field:
            return _partial_string(scan)
        if not _skip_value(scan):
            return None


def _partial_string(scan: _Scan) -> str | None:
    if scan.peek() != '"':
        return None
    scan.i += 1
    chars: list[str] = []
    simple = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}
    while scan.i < scan.n:
        char = scan.raw[scan.i]
        scan.i += 1
        if char == '"':
            return "".join(chars)
        if char != "\\":
            if ord(char) < 32 or 0xD800 <= ord(char) <= 0xDFFF:
                return None
            chars.append(char)
            continue
        if scan.i >= scan.n:
            break
        escaped = scan.raw[scan.i]
        scan.i += 1
        if escaped in simple:
            chars.append(simple[escaped])
            continue
        if escaped != "u":
            return None
        digits = scan.raw[scan.i : scan.i + 4]
        if any(item not in "0123456789abcdefABCDEF" for item in digits):
            return None
        if len(digits) < 4:
            break
        scan.i += 4
        code = int(digits, 16)
        if 0xD800 <= code <= 0xDBFF:
            tail = scan.raw[scan.i : scan.i + 6]
            if len(tail) < 6:
                break
            if not tail.startswith("\\u") or any(
                item not in "0123456789abcdefABCDEF" for item in tail[2:]
            ):
                return None
            low = int(tail[2:], 16)
            if not 0xDC00 <= low <= 0xDFFF:
                return None
            code = 0x10000 + ((code - 0xD800) << 10) + low - 0xDC00
            scan.i += 6
        elif 0xDC00 <= code <= 0xDFFF:
            return None
        chars.append(chr(code))
    return "".join(chars)
