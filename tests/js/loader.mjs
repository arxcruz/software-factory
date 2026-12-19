// Node's stand-in for the browser's import map: the page's bare names and absolute paths
// ("preact", "/ui/lib.mjs", "/hub/settings.mjs", "/board/main.mjs") resolve to the files in the repository.
import {pathToFileURL} from "node:url";
import path from "node:path";

const root = path.resolve(import.meta.dirname, "../..");
const ui = path.join(root, "src/factory/core/ui");
const MAP = {"preact": path.join(ui, "vendor/preact.mjs"), "preact/hooks": path.join(ui, "vendor/hooks.mjs"), "htm": path.join(ui, "vendor/htm.mjs")};
const PREFIX = {"/ui/": ui, "/hub/": path.join(root, "src/factory/core/hub_page"), "/board/": path.join(root, "dashboard/board")};

export async function resolve(specifier, context, next) {
  if (MAP[specifier]) return next(pathToFileURL(MAP[specifier]).href, context);
  for (const [prefix, dir] of Object.entries(PREFIX))
    if (specifier.startsWith(prefix)) return next(pathToFileURL(path.join(dir, specifier.slice(prefix.length))).href, context);
  return next(specifier, context);
}
