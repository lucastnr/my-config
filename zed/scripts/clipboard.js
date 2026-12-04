// Clipboard helper for send-to-claude.py. Run with `osascript -l JavaScript`.
//
//   save <dir>     copy every item and type on the clipboard into <dir>
//   restore <dir>  put back exactly what `save` stored
//   set <text>     put plain text on the clipboard
//
// Everything this helper writes is marked org.nspasteboard.TransientType, the
// convention clipboard history tools (Raycast, Maccy, Alfred, Paste) follow to
// leave an entry out of their history.
ObjC.import("AppKit");

const TRANSIENT = "org.nspasteboard.TransientType";

function writeItems(items) {
  const pb = $.NSPasteboard.generalPasteboard;
  pb.clearContents;
  if (items.length === 0) return;
  const objects = $.NSMutableArray.alloc.init;
  for (const fill of items) {
    const item = $.NSPasteboardItem.alloc.init;
    fill(item);
    item.setDataForType($.NSData.data, TRANSIENT);
    objects.addObject(item);
  }
  pb.writeObjects(objects);
}

function save(dir) {
  const fm = $.NSFileManager.defaultManager;
  fm.createDirectoryAtPathWithIntermediateDirectoriesAttributesError(dir, true, $(), null);
  const items = $.NSPasteboard.generalPasteboard.pasteboardItems;
  const manifest = [];
  const count = items.isNil() ? 0 : items.count;
  for (let i = 0; i < count; i++) {
    const item = items.objectAtIndex(i);
    const types = item.types;
    const entries = [];
    for (let j = 0; j < types.count; j++) {
      const type = ObjC.unwrap(types.objectAtIndex(j));
      const data = item.dataForType(type);
      if (data.isNil()) continue;
      const file = `${dir}/${i}-${j}`;
      data.writeToFileAtomically(file, true);
      entries.push({ type, file });
    }
    manifest.push(entries);
  }
  $(JSON.stringify(manifest)).writeToFileAtomicallyEncodingError(
    `${dir}/manifest.json`, true, $.NSUTF8StringEncoding, null);
}

function restore(dir) {
  const json = $.NSString.stringWithContentsOfFileEncodingError(
    `${dir}/manifest.json`, $.NSUTF8StringEncoding, null);
  const manifest = JSON.parse(ObjC.unwrap(json));
  writeItems(manifest.map((entries) => (item) => {
    for (const { type, file } of entries) {
      item.setDataForType($.NSData.dataWithContentsOfFile(file), type);
    }
  }));
}

function run(argv) {
  const [command, arg] = argv;
  if (command === "save") save(arg);
  else if (command === "restore") restore(arg);
  else if (command === "set") writeItems([(item) => item.setStringForType(arg, "public.utf8-plain-text")]);
  else throw new Error(`unknown command: ${command}`);
}
