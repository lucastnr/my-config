#!/usr/bin/env python3
"""Send the current Zed selection to the Claude desktop app as an @-mention.

Run from a Zed task. Builds a reference like `@src/foo.ts#L10-12`, switches to
Claude, and pastes it into the focused prompt box (without sending). Your
clipboard is restored afterwards.

Zed only exposes the cursor position (ZED_ROW / ZED_COLUMN) and the selected
text, not the selection range, so the range is worked out by finding the
selected text in the file next to the cursor.
"""

import json
import os
import subprocess
import sys
import time
from datetime import datetime

# "list": each reference is a list item, "- @file#L2-3: your comment".
# "plain": "@file#L2-3 your comment", with a blank line between references.
STYLE = "list"
# Override with SEND_TO_CLAUDE_APP to paste into another app (handy for testing).
CLAUDE_BUNDLE_ID = os.environ.get("SEND_TO_CLAUDE_APP", "com.anthropic.claudefordesktop")
# A second reference sent within this many seconds starts on a new line.
NEW_LINE_WINDOW_SECONDS = 15 * 60
STATE_FILE = os.path.expanduser("~/.cache/zed-send-to-claude.last")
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


def run_osascript(script):
    return subprocess.run(["osascript", "-e", script], capture_output=True, text=True)


def message_sent_since(since):
    """True if a message was sent in any Claude Code session after `since`.

    Claude's prompt box can't be read from outside, but each sent message is
    appended to a transcript under ~/.claude/projects, so a message sent after
    the last reference means the box was emptied.
    """
    root = os.path.expanduser("~/.claude/projects")
    try:
        projects = os.listdir(root)
    except OSError:
        return False
    for project in projects:
        folder = os.path.join(root, project)
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for name in names:
            path = os.path.join(folder, name)
            if not name.endswith(".jsonl"):
                continue
            try:
                if os.path.getmtime(path) <= since:
                    continue
                with open(path, "rb") as f:
                    f.seek(max(0, os.path.getsize(path) - 256 * 1024))
                    tail = f.read().decode("utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for line in reversed(tail):
                try:
                    entry = json.loads(line)
                    stamp = datetime.fromisoformat(entry["timestamp"].replace("Z", "+00:00")).timestamp()
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
                if stamp <= since:
                    break
                if entry.get("type") != "user" or entry.get("isMeta"):
                    continue
                content = entry.get("message", {}).get("content")
                if isinstance(content, list) and any(
                    isinstance(c, dict) and c.get("type") == "tool_result" for c in content
                ):
                    continue
                return True
    return False


def log_run(ref):
    entry = {k: v for k, v in os.environ.items() if k.startswith("ZED_")}
    entry["ref"] = ref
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
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    log_run(ref)

    now = time.time()
    try:
        last = os.path.getmtime(STATE_FILE)
        recent = now - last < NEW_LINE_WINDOW_SECONDS and not message_sent_since(last)
    except OSError:
        recent = False
    if STYLE == "list":
        payload = ("\n" if recent else "") + f"- {ref}: "
    else:
        payload = ("\n\n" if recent else "") + ref + " "
    with open(STATE_FILE, "w") as f:
        f.write(ref)

    old_clipboard = subprocess.run(["pbpaste"], capture_output=True).stdout
    subprocess.run(["pbcopy"], input=payload.encode())

    subprocess.run(["open", "-b", CLAUDE_BUNDLE_ID])
    result = run_osascript(
        f'''
        tell application id "{CLAUDE_BUNDLE_ID}" to activate
        delay 0.35
        tell application "System Events" to keystroke "v" using command down
        '''
    )
    if result.returncode != 0:
        # Most likely Zed lacks Accessibility permission: leave the reference
        # on the clipboard so it can be pasted by hand.
        run_osascript(
            'display notification "Reference copied. Press Cmd+V in Claude '
            '(grant Zed Accessibility access to paste automatically)." '
            'with title "Send to Claude"'
        )
        sys.exit(result.stderr.strip())

    time.sleep(0.3)
    subprocess.run(["pbcopy"], input=old_clipboard)


if __name__ == "__main__":
    main()
