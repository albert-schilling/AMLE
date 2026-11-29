"""The command line. ``main`` parses the arguments and runs one subcommand.

- ``args``: the arguments, one typed object per subcommand.
- ``tickets``: ``run`` and ``resume``.
- ``kb``: ``kb-index`` and ``kb-eval``.
"""

from .main import main

__all__ = ["main"]
