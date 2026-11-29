"""Customer memory: what earlier tickets of the same customer were about.

The rest of the app imports from here; only tests import the submodules directly.
"""

from .store import MemoryStore, open_memory_store

__all__ = ["MemoryStore", "open_memory_store"]
