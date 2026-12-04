// Paste helper for send-to-claude.py. Run with `osascript -l JavaScript`.
//
//   paste.js <bundle id> <reference> <separator when the box has text>
//
// Appends <reference> to the focused text box of the app, which the caller has
// already asked to come to the front. In one process, to keep it fast:
//   1. save everything on the clipboard (every item, every type)
//   2. read the box: paste a marker at the end, Cmd+A, Cmd+C, then remove the
//      marker and leave the cursor at the end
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
const KEY = { a: 0, c: 8, v: 9, z: 6, backspace: 51, right: 124, down: 125 };
// Pasted at the end of the box so it is never empty when copied, then removed.
// Plain ASCII, so no editor rewrites it.
const MARKER = "^~^";
// Pause after each key: Electron apps drop keys that arrive back to back.
const KEY_GAP = 0.015;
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
  sleep(KEY_GAP);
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

  // Read the box. An empty box copies nothing, which looks the same as a key
  // press the app wasn't ready for, so first paste a marker at the end
  // (Cmd+Down, Cmd+V): then a copy that worked always returns at least the
  // marker. Retry until one does. Nothing is selected while pasting, so a
  // lost key can't replace what's in the box.
  let copied = null;
  for (let attempt = 0; attempt < 5 && copied === null; attempt++) {
    setText(MARKER);
    const before = pb.changeCount;
    press(KEY.down, true);
    press(KEY.v, true);
    press(KEY.a, true);
    press(KEY.c, true);
    if (waitFor(() => pb.changeCount !== before, 0.4)) {
      copied = ObjC.unwrap(pb.stringForType("public.utf8-plain-text")) || "";
    }
  }
  // Deselect, twice and in two ways: if the selection survived, the paste
  // below would replace everything in the box.
  press(KEY.right, false);
  press(KEY.down, true);

  // Remove the markers again. Normally they sit at the very end.
  const parts = (copied || "").split(MARKER);
  const markers = parts.length - 1;
  const atEnd = markers > 0 && parts[markers].trim() === "";
  // Text after the last marker is only what the app appended when copying.
  const existing = (atEnd ? parts.slice(0, markers) : parts).join("");
  if (atEnd) {
    for (let i = 0; i < markers * MARKER.length; i++) press(KEY.backspace, false);
  } else {
    // A marker landed mid-text (Cmd+Down was lost): undo those pastes.
    for (let i = 0; i < markers; i++) press(KEY.z, true);
    press(KEY.down, true);
  }

  let prefix = "";
  if (existing.trim()) {
    const trailing = existing.length - existing.replace(/\n+$/, "").length;
    prefix = separator.slice(Math.min(trailing, separator.length));
  }
  setText(prefix + reference);
  press(KEY.down, true);
  press(KEY.v, true);
  const pastedAt = Date.now();

  sleep(0.3);
  restoreClipboard(saved);
  return `ok ${pastedAt}`;
}
