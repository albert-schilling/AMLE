"""Data from outside the workflow: ticket and result files, customer records.

Stand-ins for a database or API. The rest of the app imports from here; only tests
import the submodules directly.
"""

from .customers import get_customer
from .tickets import load_tickets, merge_results, save_results

__all__ = ["get_customer", "load_tickets", "merge_results", "save_results"]
