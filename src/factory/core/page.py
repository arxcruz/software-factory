"""The pages of the board and the hub: plain files, served as they are.

A page is a folder with an `index.html`, a `style.css` and ES modules (Preact components, see
`ui/vendor/VENDOR.md`). There is no build step: the browser loads the modules itself, through the
import map in `index.html`. The shared library and components live in `ui/` and are served under
`/ui/`; each page's own files under `/board/` or `/hub/`.

`static(prefixes, path)` is the one place that turns a URL into a file: only the page's folders,
only `.mjs`, `.js`, `.css` and `.html`, never a path that leaves the folder.
"""
from pathlib import Path
from urllib.parse import unquote

UI_DIR = Path(__file__).resolve().parent / "ui"
TYPES = {".mjs": "text/javascript; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".html": "text/html; charset=utf-8"}


def index(folder):
    return (Path(folder) / "index.html").read_text(encoding="utf-8")


def static(prefixes, path):
    """(content type, bytes) of the file a URL path names under one of the prefixes, else None."""
    path = path.split("?", 1)[0].split("#", 1)[0]
    for prefix, root in prefixes.items():
        if not path.startswith(prefix):
            continue
        root = Path(root).resolve()
        target = (root / unquote(path[len(prefix):])).resolve()
        if target.suffix not in TYPES or root not in target.parents or not target.is_file():
            return None
        return TYPES[target.suffix], target.read_bytes()
    return None
