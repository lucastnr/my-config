#!/usr/bin/env python3
"""Send the current Zed selection to the Claude desktop app as an @-mention.

Run from a Zed task. Builds a reference like `@src/foo.ts#L10-12`, switches to
Claude, and appends it to the prompt box (without sending). paste.js does the
pasting and puts your clipboard back exactly as it was.

Zed only exposes the cursor position (ZED_ROW / ZED_COLUMN) and the selected
text, not the selection range, so the range is worked out by finding the
selected text in the file next to the cursor.
"""

import json
import os
import subprocess
import sys
import time

STARTED = time.time()

# "list": each reference is a list item, "- @file#L2-3: your comment".
# "plain": "@file#L2-3 your comment", with a blank line between references.
STYLE = "list"
# Override with SEND_TO_CLAUDE_APP to paste into another app (handy for testing).
CLAUDE_BUNDLE_ID = os.environ.get("SEND_TO_CLAUDE_APP", "com.anthropic.claudefordesktop")
# What Zed passed in on recent runs, for debugging.
LOG_FILE = os.path.expanduser("~/.cache/zed-send-to-claude.log")


def line_col(text, offset):
    """1-based (line, column) of a character offset."""
    line = text.count("\n", 0, offset) + 1
    col = offset - (text.rfind("\n", 0, offset) + 1) + 1
    return line, col


def selection_range(path, selected, row, col):
    """Return (start_line, start_col, end_line, end_col), end exclusive."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        text = None

    if text is not None:
        candidates = []
        i = text.find(selected)
        while i != -1:
            start = line_col(text, i)
            end = line_col(text, i + len(selected))
            if (row, col) in (start, end):
                score = 0  # cursor sits exactly on one end of this match
            elif start[0] <= row <= end[0]:
                score = 1
            else:
                score = 2 + min(abs(row - start[0]), abs(row - end[0]))
            candidates.append((score, start, end))
            i = text.find(selected, i + 1)
        if candidates:
            _, start, end = min(candidates)
            return start[0], start[1], end[0], end[1]

    # File unreadable or unsaved changes: assume the cursor is at the end.
    n = selected.count("\n")
    return row - n, 1, row, col


def build_reference():
    rel = os.environ.get("ZED_RELATIVE_FILE") or os.environ.get("ZED_FILE")
    if not rel:
        sys.exit("No file open in Zed.")
    path = os.environ.get("ZED_FILE", rel)
    row = int(os.environ.get("ZED_ROW", "1"))
    col = int(os.environ.get("ZED_COLUMN", "1"))
    selected = os.environ.get("ZED_SELECTED_TEXT", "")

    # Quote paths with spaces so the mention doesn't stop at the first space.
    mention = f'@"{rel}"' if " " in rel else f"@{rel}"

    if not selected.strip():
        return f"{mention}#L{row}"

    # Whole file selected (Cmd+A): mention the file without line numbers.
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            if selected.strip() == f.read().strip():
                return mention
    except OSError:
        pass

    s_line, s_col, e_line, e_col = selection_range(path, selected, row, col)
    # A selection of whole lines usually ends at column 1 of the next line.
    if e_col == 1 and e_line > s_line:
        e_line -= 1

    ref = f"{mention}#L{s_line}" if s_line == e_line else f"{mention}#L{s_line}-{e_line}"

    # Part of a single line: say which part, since #L only names lines.
    if s_line == e_line and "\n" not in selected.strip("\n"):
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                full_line = f.read().split("\n")[s_line - 1]
        except (OSError, IndexError):
            full_line = None
        if full_line is None or selected.strip() != full_line.strip():
            snippet = selected.strip().replace("`", "'")
            ref += f" (`{snippet}`)"
    return ref


PASTE_HELPER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "paste.js")


def log_run(ref, status):
    entry = {k: v for k, v in os.environ.items() if k.startswith("ZED_")}
    entry["ref"] = ref
    # Epoch seconds: script start, Cmd+V pressed, script end.
    entry["started"] = round(STARTED, 3)
    if status.startswith("ok "):
        entry["pasted"] = round(float(status.split()[1]) / 1000, 3)
    entry["finished"] = round(time.time(), 3)
    try:
        with open(LOG_FILE) as f:
            lines = f.readlines()[-19:]
    except OSError:
        lines = []
    lines.append(json.dumps(entry) + "\n")
    with open(LOG_FILE, "w") as f:
        f.writelines(lines)


def main():
    ref = build_reference()
    if STYLE == "list":
        reference, separator = f"- {ref}: ", "\n"
    else:
        reference, separator = ref + " ", "\n\n"

    # Bring Claude forward, then let paste.js do the rest in one process: it
    # reads the prompt box, pastes, and puts the clipboard back as it was.
    subprocess.Popen(["open", "-b", CLAUDE_BUNDLE_ID])
    result = subprocess.run(
        ["osascript", "-l", "JavaScript", PASTE_HELPER, CLAUDE_BUNDLE_ID, reference, separator],
        capture_output=True,
        text=True,
    )
    status = result.stdout.strip()
    os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
    log_run(ref, status)
    if not status.startswith("ok"):
        hint = (
            " (grant Zed Accessibility access to paste automatically)"
            if status == "no-accessibility"
            else ""
        )
        subprocess.run(
            [
                "osascript",
                "-e",
                f'display notification "Reference copied. Press Cmd+V in Claude{hint}." '
                'with title "Send to Claude"',
            ]
        )
        sys.exit(status or result.stderr.strip())


if __name__ == "__main__":
    main()
