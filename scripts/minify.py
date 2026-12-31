#!/usr/bin/env python3
"""Conservative ES5/CSS minifier for the MeuTV Orsay widget.

Removes comments and leading/trailing whitespace, keeps newlines and string/
regex literals untouched. No renaming, no syntax rewriting: safe for Maple2012.
"""
import re
import sys
from pathlib import Path

KEYWORD_BEFORE_REGEX = (
    "return", "typeof", "instanceof", "case", "delete", "void", "new",
    "in", "of", "do", "else", "yield",
)


def strip_js_comments(src: str) -> str:
    out = []
    i, n = 0, len(src)
    quote = ""
    while i < n:
        c = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if quote:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(src[i + 1])
                i += 2
                continue
            if c == quote:
                quote = ""
            i += 1
            continue
        if c in ("'", '"', "`"):
            quote = c
            out.append(c)
            i += 1
            continue
        if c == "/" and nxt == "/":
            while i < n and src[i] != "\n":
                i += 1
            continue
        if c == "/" and nxt == "*":
            i += 2
            while i < n and not (src[i] == "*" and i + 1 < n and src[i + 1] == "/"):
                if src[i] == "\n":
                    out.append("\n")
                i += 1
            i += 2
            continue
        if c == "/":
            # Regex literal or division? Inspect the previous significant char.
            prev = ""
            for ch in reversed(out):
                if ch not in " \t\r\n":
                    prev = ch
                    break
            prev_word = ""
            if prev and (prev.isalnum() or prev in "_$"):
                tail = "".join(out[-64:]).rstrip()
                m = re.search(r"([A-Za-z_$][A-Za-z0-9_$]*)$", tail)
                prev_word = m.group(1) if m else ""
            regex_ok = (not prev) or prev in "(,=:[!&|?{};+-*%<>~^" or prev_word in KEYWORD_BEFORE_REGEX
            if regex_ok:
                out.append(c)
                i += 1
                in_class = False
                while i < n:
                    rc = src[i]
                    out.append(rc)
                    if rc == "\\" and i + 1 < n:
                        out.append(src[i + 1])
                        i += 2
                        continue
                    if rc == "[":
                        in_class = True
                    elif rc == "]":
                        in_class = False
                    elif rc == "/" and not in_class:
                        i += 1
                        break
                    elif rc == "\n":
                        break
                    i += 1
                while i < n and (src[i].isalnum() or src[i] in "_$"):
                    out.append(src[i])
                    i += 1
                continue
        out.append(c)
        i += 1
    return "".join(out)


def minify_js(src: str) -> str:
    src = strip_js_comments(src)
    lines = []
    for line in src.split("\n"):
        line = line.strip()
        if line:
            lines.append(line)
    return "\n".join(lines) + "\n"


def minify_css(src: str) -> str:
    # Drop comments outside strings.
    out = []
    i, n = 0, len(src)
    quote = ""
    while i < n:
        c = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if quote:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(src[i + 1])
                i += 2
                continue
            if c == quote:
                quote = ""
            i += 1
            continue
        if c in ("'", '"'):
            quote = c
            out.append(c)
            i += 1
            continue
        if c == "/" and nxt == "*":
            i += 2
            while i < n and not (src[i] == "*" and i + 1 < n and src[i + 1] == "/"):
                i += 1
            i += 2
            continue
        out.append(c)
        i += 1

    # Collapse whitespace, then tighten punctuation outside strings.
    text = "".join(out)
    # CSS requires @charset to be the very first rule; when concatenating
    # style.css + meutv.css keep exactly one at the top.
    text = re.sub(r'@charset\s+"[^"]*";\s*', '', text)
    text = '@charset "utf-8"; ' + text.lstrip()
    text = re.sub(r"\s+", " ", text)
    result = []
    quote = ""
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if quote:
            result.append(c)
            if c == "\\" and i + 1 < n:
                result.append(text[i + 1])
                i += 2
                continue
            if c == quote:
                quote = ""
            i += 1
            continue
        if c in ("'", '"'):
            quote = c
            result.append(c)
            i += 1
            continue
        if c in "{};:,>":
            while result and result[-1] == " ":
                result.pop()
            result.append(c)
            while i + 1 < n and text[i + 1] == " ":
                i += 1
            i += 1
            continue
        result.append(c)
        i += 1
    return "".join(result).strip() + "\n"


def main() -> int:
    if len(sys.argv) < 4:
        print("Uso: minify.py <modo js|css> <saida> <entrada1> [entrada2...]", file=sys.stderr)
        return 1
    mode, output = sys.argv[1], Path(sys.argv[2])
    sources = sys.argv[3:]
    parts = []
    for name in sources:
        parts.append(Path(name).read_text(encoding="utf-8"))
    joined = "\n;\n".join(parts) if mode == "js" else "\n".join(parts)
    result = minify_js(joined) if mode == "js" else minify_css(joined)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(result, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
