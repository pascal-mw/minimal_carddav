import hashlib
import re


def make_uid(source_id: str) -> str:
    return hashlib.sha256(source_id.encode()).hexdigest()[:32]


# Control characters (incl. CR/LF) must never reach a vCard line unescaped,
# otherwise a value could start a new property ("vCard injection").
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def strip_control(value) -> str:
    """Remove all control characters (for non-text values like TEL, EMAIL, UID)."""
    return _CONTROL_CHARS.sub("", str(value or ""))


def escape_text(value) -> str:
    """Escape a TEXT value according to RFC 6350 section 3.4 / RFC 2426 section 4.

    Backslash, comma and semicolon are escaped, line breaks become a literal
    ``\\n`` and all remaining control characters are removed.
    """
    value = str(value or "")
    value = value.replace("\\", "\\\\")
    value = value.replace(";", "\\;").replace(",", "\\,")
    value = value.replace("\r\n", "\\n").replace("\r", "\\n").replace("\n", "\\n")
    return _CONTROL_CHARS.sub("", value)


def fold_line(line: str, limit: int = 75) -> str:
    """Fold a content line to at most ``limit`` octets (RFC 6350 section 3.2).

    Continuation lines start with a single space. Multi-byte UTF-8 characters
    are never split.
    """
    if len(line.encode("utf-8")) <= limit:
        return line

    parts = []
    current = ""
    current_len = 0
    max_len = limit
    for char in line:
        char_len = len(char.encode("utf-8"))
        if current_len + char_len > max_len:
            parts.append(current)
            current = ""
            current_len = 0
            max_len = limit - 1  # leading space of continuation lines
        current += char
        current_len += char_len
    parts.append(current)
    return "\r\n ".join(parts)
