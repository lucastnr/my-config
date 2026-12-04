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
import shutil
import tempfile
import time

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


CLIPBOARD_HELPER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "clipboard.js")


def clipboard(*args):
    """Run clipboard.js: save/restore every clipboard type, or set text."""
    subprocess.run(["osascript", "-l", "JavaScript", CLIPBOARD_HELPER, *args], capture_output=True)


def run_osascript(script):
    return subprocess.run(["osascript", "-e", script], capture_output=True, text=True)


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


def separator(existing):
    """What to put before the new reference, given the prompt box's text."""
    if not existing.strip():
        return ""
    wanted = "\n" if STYLE == "list" else "\n\n"
    # Don't double up on line breaks the box already ends with.
    trailing = len(existing) - len(existing.rstrip("\n"))
    return wanted[min(trailing, len(wanted)):]


def main():
    ref = build_reference()
    os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)
    log_run(ref)
    reference = f"- {ref}: " if STYLE == "list" else ref + " "

    # Save everything on the clipboard (images, files, formatted text) so it
    # can be put back exactly; what this script puts there is marked transient
    # so clipboard history tools skip it.
    saved = tempfile.mkdtemp(prefix="send-to-claude-")
    clipboard("save", saved)
    try:
        error = paste_into_claude(reference)
        if not error:
            time.sleep(0.3)
            clipboard("restore", saved)
    finally:
        shutil.rmtree(saved, ignore_errors=True)
    if error:
        sys.exit(error)


def paste_into_claude(reference):
    """Paste into Claude's prompt box; return an error message on failure."""
    # Read what's already in Claude's prompt box: select all, copy, then press
    # Right to deselect and put the cursor at the end. If the box is empty,
    # nothing is copied and the marker stays on the clipboard.
    marker = f"send-to-claude-{time.time()}"
    clipboard("set", marker)
    subprocess.run(["open", "-b", CLAUDE_BUNDLE_ID])
    result = run_osascript(
        f'''
        tell application id "{CLAUDE_BUNDLE_ID}" to activate
        delay 0.35
        tell application "System Events"
            keystroke "a" using command down
            keystroke "c" using command down
            delay 0.15
            key code 124
        end tell
        '''
    )
    if result.returncode != 0:
        # Most likely Zed lacks Accessibility permission: leave the reference
        # on the clipboard so it can be pasted by hand.
        clipboard("set", reference)
        run_osascript(
            'display notification "Reference copied. Press Cmd+V in Claude '
            '(grant Zed Accessibility access to paste automatically)." '
            'with title "Send to Claude"'
        )
        return result.stderr.strip() or "paste failed"

    copied = subprocess.run(["pbpaste"], capture_output=True, text=True).stdout
    existing = "" if copied == marker else copied

    clipboard("set", separator(existing) + reference)
    return run_osascript('tell application "System Events" to keystroke "v" using command down').stderr.strip()


if __name__ == "__main__":
    main()
