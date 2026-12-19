"""A page of the board or the hub, from its files.

Each page is a folder of plain files: `index.html`, `style.css` and `app.js`. The server
reads them once, when it starts, and serves one document with the style and the script
inlined (and the shared confirm modal added), so a page is still a single request with no
asset URLs. No framework and no build step.
"""
from pathlib import Path

from factory.core import confirm_modal

STYLE_TAG = '<link rel="stylesheet" href="style.css">'
SCRIPT_TAG = '<script src="app.js"></script>'


def load(folder):
    folder = Path(folder)
    html = (folder / "index.html").read_text(encoding="utf-8")
    for tag in (STYLE_TAG, SCRIPT_TAG):
        if html.count(tag) != 1:
            raise ValueError(f"{folder / 'index.html'} must contain {tag} exactly once")
    css = (folder / "style.css").read_text(encoding="utf-8")
    js = (folder / "app.js").read_text(encoding="utf-8")
    return (html.replace(STYLE_TAG, "<style>\n" + css + confirm_modal.CSS + "</style>")
                .replace(SCRIPT_TAG, "<script>" + confirm_modal.JS + "\n" + js + "</script>"))
