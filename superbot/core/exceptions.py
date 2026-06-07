"""Control-flow exceptions for handler dispatch."""


class StopPropagation(Exception):
    """Stop dispatching the current event to lower-priority handlers."""


class Finished(StopPropagation):
    """Mark the current handler as finished and stop further dispatch."""
