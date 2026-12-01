"""The knowledge base commands: index the documents, compare chunk settings."""

from collections.abc import Sequence

from ..config import Settings
from ..knowledge import (
    BuildResult,
    KnowledgeEvaluation,
    compare_chunk_settings,
    compare_thresholds,
    fastembed_embedder,
    load_documents,
    load_questions,
    open_knowledge_base,
)
from ..observability import get_loggers

logger, safe_log = get_loggers(__name__)


def index_knowledge(settings: Settings) -> BuildResult:
    """Embed the knowledge base into PostgreSQL, unless it is unchanged.

    The only command that may download the embedding model.
    """
    docs = load_documents(settings.knowledge_base_path)

    with open_knowledge_base(settings, fastembed_embedder(download=True)) as knowledge:
        result = knowledge.build(docs)

    safe_log.info(
        "Knowledge index %d (%s, size %d, overlap %d): %d chunks from %d documents, %s",
        result.index_id,
        settings.embedding_model,
        settings.chunk_size,
        settings.chunk_overlap,
        result.chunk_count,
        len(docs),
        "unchanged" if result.reused else "rebuilt",
    )
    return result


def evaluate_knowledge(
    settings: Settings,
    chunk_settings: Sequence[tuple[int, int]],
    thresholds: Sequence[float],
) -> KnowledgeEvaluation:
    """Search the labelled questions with an index per (size, overlap), and compare
    minimum scores on the configured chunk setting.

    Builds missing indexes with the local model; changes nothing for ``run``, which
    keeps using the chunk setting from the settings.
    """
    docs = load_documents(settings.knowledge_base_path)
    questions = load_questions(settings.knowledge_questions_path)

    with open_knowledge_base(settings, fastembed_embedder()) as knowledge:
        results = compare_chunk_settings(knowledge, docs, questions, chunk_settings)
        knowledge.build(docs)  # the configured index; skipped if unchanged
        threshold_results = compare_thresholds(knowledge.search, questions, thresholds)

    for result in results:
        safe_log.info(
            "Chunk size %d, overlap %d: %d chunks, MRR vector %.2f, keyword %.2f",
            result.chunk_size,
            result.chunk_overlap,
            result.chunk_count,
            result.vector.mean_reciprocal_rank,
            result.keyword.mean_reciprocal_rank,
        )
    for threshold in threshold_results:
        safe_log.info(
            "Min score %.2f: answer kept %.2f, answerable without passage %.2f, "
            "unanswerable without passage %.2f",
            threshold.min_score,
            threshold.answer_kept,
            threshold.answerable_unsourced,
            threshold.unanswerable_unsourced,
        )
    return KnowledgeEvaluation(results, threshold_results)
