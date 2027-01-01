"""iitb: a command-line surface for IIT Bombay portals, built agent-first.

This package is the shell and nothing more: the command tree, the help text,
the output envelope, and the error-code registry. Every implementation lives
in the public `iitb_core` package, which this one imports and never
inspects.
"""

import time

# When this process started, as near as this package can tell: wall clock for
# the run log's start time, monotonic for its duration. Here because this is
# the first line of ours that runs, ahead of every other import.
STARTED = (time.time(), time.monotonic())

__version__ = "0.1.0"
