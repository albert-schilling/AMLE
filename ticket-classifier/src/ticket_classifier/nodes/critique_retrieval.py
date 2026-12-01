from ..config import get_settings
from ..models import RetrievalStepError, TicketState, TicketUpdate
from ..observability import get_loggers
from .names import CRITIQUE_RETRIEVAL

logger, safe_log = get_loggers(__name__)


def node_critique_retrieval(state: TicketState) -> TicketUpdate:
    """Judge the latest search: ok if a passage passed the minimum score.

    Only the score, no model call: this check decides whether to pay for a reword.
    """
    retrieval = state["retrieval"]
    if retrieval.result is None:
        raise RetrievalStepError(
            f"{CRITIQUE_RETRIEVAL} needs a result from retrieve_knowledge"
        )
    judged = retrieval.judged(retrieval.result.has_sources)
    max_attempts = get_settings().knowledge_max_attempts

    if judged.ok:
        verdict = "ok"
    elif judged.can_reword(max_attempts):
        verdict = "weak, rewording the query"
    else:
        verdict = "weak, attempts spent: the reply goes on without sources"
    best = retrieval.result.best_found_score
    safe_log.info(
        "Ticket %s attempt %d of %d: best found score %s, %s",
        state["ticket"].id,
        judged.attempts,
        judged.attempt_limit(max_attempts),
        "none" if best is None else f"{best:.3f}",
        verdict,
    )
    return {"retrieval": judged}
