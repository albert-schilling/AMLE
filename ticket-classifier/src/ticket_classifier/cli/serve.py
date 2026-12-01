"""The mcp-serve command: publish policy search and customer lookup over stdio."""

from ..config import Settings
from ..knowledge import fastembed_embedder, open_knowledge_base
from ..observability import get_loggers
from ..tools import build_server

logger, safe_log = get_loggers(__name__)


def serve_mcp(settings: Settings) -> None:
    """Run the MCP server on stdin and stdout until the client closes it.

    The knowledge base is opened and checked once, before the first request. Stdout
    carries the protocol: logs go to stderr and the log file only.
    """
    with open_knowledge_base(
        settings, fastembed_embedder(), autocommit=True
    ) as knowledge:
        knowledge.require_index()
        safe_log.info("MCP server ready on stdio")
        build_server(knowledge).run("stdio")
