import time


def now():
    """UTC timestamp in the format every state file uses."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
