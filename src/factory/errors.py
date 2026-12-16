"""Errors a command raises on purpose. The CLI prints the message as is and
exits with `code`; anything else is a bug and shows a traceback."""


class FactoryError(Exception):
    """A runtime problem the owner can act on (exit code 1 by default)."""

    code = 1

    def __init__(self, message, code=None):
        super().__init__(message)
        if code is not None:
            self.code = code


class UsageError(FactoryError):
    """The command was called wrongly (exit code 2, like argparse)."""

    code = 2


class NotApproved(FactoryError):
    """The owner has not approved yet (exit code 3)."""

    code = 3
