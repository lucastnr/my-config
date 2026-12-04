// Paste helper for send-to-claude.py. Run with `osascript -l JavaScript`.
//
//   paste.js <bundle id> <reference> <separator when the box has text>
//
// Appends <reference> to the focused text box of the app, which the caller has
// already asked to come to the front. In one process, to keep it fast:
//   1. save everything on the clipboard (every item, every type)
//   2. read the box: Cmd+A, Cmd+C, then Right to put the cursor at the end
//   3. paste the reference, with the separator first if the box had text
//   4. put the clipboard back exactly as it was
// What this script writes to the clipboard is marked
// org.nspasteboard.TransientType, which clipboard history tools skip.
//
// Keys are posted as key codes (physical keys on a QWERTY layout).
ObjC.import("AppKit");
ObjC.import("CoreGraphics");
ObjC.import("ApplicationServices");

const TRANSIENT = "org.nspasteboard.TransientType";
const KEY = { a: 0, c: 8, v: 9, right: 124 };
const pb = $.NSPasteboard.generalPasteboard;

function sleep(seconds) {
  // Spinning the run loop also lets AppKit notice app activation changes.
  $.NSRunLoop.currentRunLoop.runUntilDate($.NSDate.dateWithTimeIntervalSinceNow(seconds));
}

function waitFor(condition, timeout) {
  const end = Date.now() + timeout * 1000;
  while (Date.now() < end) {
    if (condition()) return true;
    sleep(0.01);
  }
  return condition();
}

function press(key, command) {
  for (const down of [true, false]) {
    const event = $.CGEventCreateKeyboardEvent($(), key, down);
    $.CGEventSetFlags(event, command ? $.kCGEventFlagMaskCommand : 0);
    $.CGEventPost($.kCGHIDEventTap, event);
  }
}

function saveClipboard() {
  const saved = [];
  const items = pb.pasteboardItems;
  const count = items.isNil() ? 0 : items.count;
  for (let i = 0; i < count; i++) {
    const item = items.objectAtIndex(i);
    const types = item.types;
    const entries = [];
    for (let j = 0; j < types.count; j++) {
      const type = types.objectAtIndex(j);
      const data = item.dataForType(type);
      if (!data.isNil()) entries.push({ type, data });
    }
    saved.push(entries);
  }
  return saved;
}

function writeClipboard(fillers) {
  pb.clearContents;
  if (fillers.length === 0) return;
  const objects = $.NSMutableArray.alloc.init;
  for (const fill of fillers) {
    const item = $.NSPasteboardItem.alloc.init;
    fill(item);
    item.setDataForType($.NSData.data, TRANSIENT);
    objects.addObject(item);
  }
  pb.writeObjects(objects);
}

function setText(text) {
  writeClipboard([(item) => item.setStringForType(text, "public.utf8-plain-text")]);
}

function restoreClipboard(saved) {
  writeClipboard(saved.map((entries) => (item) => {
    for (const { type, data } of entries) item.setDataForType(data, type);
  }));
}

function run(argv) {
  const [bundleId, reference, separator] = argv;

  if (!$.AXIsProcessTrusted()) {
    // No Accessibility permission: leave the reference for a manual Cmd+V.
    setText(reference);
    return "no-accessibility";
  }

  const saved = saveClipboard();
  const isFront = () =>
    ObjC.unwrap($.NSWorkspace.sharedWorkspace.frontmostApplication.bundleIdentifier) === bundleId;
  if (!waitFor(isFront, 3)) {
    setText(reference);
    return "not-frontmost";
  }
  sleep(0.05);

  // Read the box. If it is empty, Cmd+C copies nothing and the count stays.
  setText("");
  const before = pb.changeCount;
  press(KEY.a, true);
  press(KEY.c, true);
  const copied = waitFor(() => pb.changeCount !== before, 0.25);
  const existing = copied ? ObjC.unwrap(pb.stringForType("public.utf8-plain-text")) || "" : "";
  press(KEY.right, false);

  let prefix = "";
  if (existing.trim()) {
    const trailing = existing.length - existing.replace(/\n+$/, "").length;
    prefix = separator.slice(Math.min(trailing, separator.length));
  }
  setText(prefix + reference);
  press(KEY.v, true);
  const pastedAt = Date.now();

  sleep(0.3);
  restoreClipboard(saved);
  return `ok ${pastedAt}`;
}
