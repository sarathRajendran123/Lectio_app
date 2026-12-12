"""
LECTIO — Cross-Encoder Reranker

The retrieval stage (bi-encoder) optimises for speed by comparing
pre-computed embeddings. The reranker uses a cross-encoder that sees
query + document together — much slower but significantly more accurate.

Model: settings.rerank_model (default cross-encoder/mmarco-mMiniLMv2-L12-H384-v1)
  - Multilingual mMARCO cross-encoder (German + English); English-only MS MARCO
    models rank German passages poorly
  - Small enough for CPU inference on ~40 candidates
  - Outputs a raw logit score (higher = more relevant)

When to rerank:
  - Always: for agent alignment queries (accuracy critical)
  - Skip:   for real-time autocomplete/search (latency critical)

Threshold filtering:
  Chunks scoring below MIN_RERANK_SCORE are dropped.
  This prevents low-quality chunks padding the context window.
"""

import threading
import logging
import math
from typing import List, Optional

from rag.chunking.chunk_models import RetrievedChunk

logger        = logging.getLogger(__name__)
RERANK_MODEL  = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
MIN_SCORE     = -5.0   # raw logit threshold (very permissive; tune upwards if noise)


class _Scores(list):
    """A plain list with the `.tolist()` the code below expects from the model's array."""
    def tolist(self):
        return list(self)


class CrossEncoderReranker:
    """
    Reranks a list of RetrievedChunks using a cross-encoder model.
    Lazy-loads the model on first use.
    """

    _instance: Optional["CrossEncoderReranker"] = None
    _lock = threading.Lock()   # one load per process, even when the four checks start at the same time

    def __init__(self, model_name: str = RERANK_MODEL):
        self.model_name = model_name
        self._model     = None
        self._scores    = {}      # (query, passage text) -> raw score; an audit asks the same question in several checks

    @classmethod
    def get_instance(cls) -> "CrossEncoderReranker":
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    from config import settings
                    cls._instance = cls(settings.rerank_model)
        return cls._instance

    def _load(self):
        if self._model is not None:
            return
        with type(self)._lock:
            if self._model is None:
                self._load_now()

    def _load_now(self):
        try:
            from sentence_transformers import CrossEncoder
            logger.info(f"Loading cross-encoder: {self.model_name}")
            self._model = CrossEncoder(self.model_name)
            logger.info("Cross-encoder loaded.")
        except ImportError:
            raise ImportError(
                "sentence-transformers not installed. "
                "Run: pip install sentence-transformers"
            )

    def rerank(
        self,
        query: str,
        chunks: List[RetrievedChunk],
        top_k: int = 10,
        min_score: float = MIN_SCORE,
    ) -> List[RetrievedChunk]:
        """
        Rerank candidates and return top_k above min_score.

        Args:
            query:     the retrieval query
            chunks:    candidates from hybrid retrieval
            top_k:     max results to return
            min_score: raw logit minimum threshold

        Returns:
            Reranked list (best first), filtered by min_score.
        """
        if not chunks:
            return []

        self._load()

        pairs   = [(query, c.text) for c in chunks]
        missing = list(dict.fromkeys(pair for pair in pairs if pair not in self._scores))
        if missing:
            if len(self._scores) > 50_000:
                self._scores.clear()
            self._scores.update(zip(missing, (float(x) for x in self._model.predict(missing))))
        scores = _Scores([self._scores[pair] for pair in pairs])

        scored = sorted(
            zip(chunks, scores.tolist()),
            key=lambda x: x[1],
            reverse=True,
        )

        results = []
        for chunk, raw_score in scored[:top_k]:
            if raw_score < min_score:
                continue
            # Cross-encoder output is a raw, UNBOUNDED logit (can be negative,
            # can be 8+, etc) — not a 0-1 similarity fraction. Every alignment
            # agent downstream treats chunk.score as a 0-1 fraction (feeds it
            # directly into percentage displays and compares it against
            # thresholds like 0.5 / 0.6 / 0.75), so we normalize it here with
            # a sigmoid before it ever leaves this module. Without this, a
            # strong match (e.g. raw logit 4.24) was being displayed as
            # "424%" and used as-is in weighted score formulas elsewhere.
            normalized_score = 1.0 / (1.0 + math.exp(-raw_score))
            # Replace bi-encoder score with cross-encoder score
            results.append(RetrievedChunk(
                chunk_id=chunk.chunk_id,
                text=chunk.text,
                score=normalized_score,
                artifact_id=chunk.artifact_id,
                artifact_type=chunk.artifact_type,
                course_id=chunk.course_id,
                page_number=chunk.page_number,
                slide_number=chunk.slide_number,
                section_title=chunk.section_title,
                week_number=chunk.week_number,
                metadata=chunk.metadata,
            ))

        logger.debug(
            f"Reranker: {len(chunks)} -> {len(results)} chunks "
            f"(top normalized score: {results[0].score:.3f})" if results else
            f"Reranker: {len(chunks)} -> 0 chunks"
        )
        return results
