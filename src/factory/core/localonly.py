"""Who may talk to a board. Neither the project board nor the hub has a login:
they bind 127.0.0.1 and answer only the owner's own page."""

LOCAL_NAMES = ("127.0.0.1", "localhost", "[::1]")


def local_request(headers, post):
    """Only the owner's own page may talk to a board. A page on another site (a
    form post, or DNS rebinding that points its name at 127.0.0.1) carries a
    Host or Origin that is not this machine's."""
    host = (headers.get("Host") or "").lower()
    name = host.rsplit(":", 1)[0] if not host.startswith("[") else host.split("]")[0] + "]"
    if name not in LOCAL_NAMES:
        return False
    origin = headers.get("Origin")
    return not post or origin is None or origin.lower() == f"http://{host}"


KEY_HEADER = "X-Factory-Key"
LOCKED = "locked: send the key in the X-Factory-Key header (run `factory key` in a terminal)"


def authorized(headers):
    """Whether a POST carries the owner's secret key. Only the header counts: not a cookie, a query or a body."""
    from factory.core import webkey
    return webkey.check(headers.get(KEY_HEADER))
