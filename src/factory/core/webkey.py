"""The secret key every POST to a board or to the hub must carry (header `X-Factory-Key`).

The key lives in a file only the owner reads (`~/.config/software-factory/web.key`, or
`$FACTORY_KEY_FILE`), outside every project folder, so a sandboxed check cannot read it. It is never
logged, never put in an argument or an environment variable, and never sent by a server."""
import hmac
import os
import secrets
import tempfile
from pathlib import Path

MIN_LENGTH = 32
_cache = {}      # path -> (mtime_ns, size, key): the servers re-read the file only when it changes


def key_file():
    override = os.environ.get("FACTORY_KEY_FILE")
    return Path(override).expanduser() if override else Path.home() / ".config" / "software-factory" / "web.key"


def _valid(text):
    return len(text) >= MIN_LENGTH and text.isascii() and all(c.isalnum() or c in "-_" for c in text)


def _read(path):
    try:
        text = path.read_text().strip()
    except (OSError, UnicodeDecodeError):
        return None
    return text if _valid(text) else None


def _write(path, key):
    """Atomically: a temp file in the same directory (0600 from the start), then a rename."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".web.key.")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(key + "\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def load_or_create():
    """The key; made on first use. A good key is never overwritten."""
    path = key_file()
    key = _read(path)
    if key:
        return key
    key = secrets.token_urlsafe(32)
    _write(path, key)
    return key


def rotate():
    """A new key: every browser has to be unlocked again."""
    key = secrets.token_urlsafe(32)
    _write(key_file(), key)
    return key


def current():
    """The key as the servers see it: re-read when the file changes (so a rotation needs no restart).
    None when there is no good key: nothing is then authorized."""
    path = key_file()
    try:
        st = path.stat()
    except OSError:
        _cache.pop(str(path), None)
        return None
    stamp = (st.st_mtime_ns, st.st_size, st.st_ino)     # a rotation is a rename: a new file
    hit = _cache.get(str(path))
    if hit and hit[0] == stamp:
        return hit[1]
    key = _read(path)
    _cache[str(path)] = (stamp, key)
    return key


def check(supplied):
    """Whether `supplied` is the key. A missing, empty or malformed value is a failure."""
    if not isinstance(supplied, str) or not supplied or not _valid(supplied):
        return False
    key = current()
    if not key:
        return False
    return hmac.compare_digest(supplied.encode(), key.encode())
