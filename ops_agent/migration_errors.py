class MigrationBlocked(RuntimeError):
    """A migration refused to run because existing records need an owner decision.

    The message is safe to print: it never contains connection details.
    """
