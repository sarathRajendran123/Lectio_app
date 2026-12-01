"""
LECTIO - Embedder (BGE family, multilingual by default)

The model comes from EMBEDDING_MODEL in .env (default BAAI/bge-m3, which handles German and English
in one vector space). English-only BGE models (bge-*-en-*) still get the retrieval instruction prefix;
multilingual models such as bge-m3 do not need one.
"""

import logging
import time
from typing import List

from rag.chunking.chunk_models import EmbeddedChunk, RawChunk

logger = logging.getLogger(__name__)

BGE_MODEL_NAME = "BAAI/bge-m3"
BGE_PREFIX     = "Represent this sentence for retrieval: "
DEFAULT_BATCH  = 16
MAX_SEQ_LENGTH = 512


def _configured_model() -> str:
    try:
        from config import settings
        return settings.embedding_model or BGE_MODEL_NAME
    except Exception:  # noqa: BLE001
        return BGE_MODEL_NAME


def uses_prefix(model_name: str) -> bool:
    n = model_name.lower()
    return "bge" in n and "-en" in n


class BGEEmbedder:
    """Singleton-style embedder: the model is loaded once and reused."""

    _instance = None

    def __init__(self, model_name: str = None, device: str = "cpu"):
        self.model_name = model_name or _configured_model()
        self.device     = device
        self.prefix     = BGE_PREFIX if uses_prefix(self.model_name) else ""
        self._model     = None

    @classmethod
    def get_instance(cls, device: str = "cpu") -> "BGEEmbedder":
        if cls._instance is None:
            cls._instance = cls(device=device)
        return cls._instance

    def _load(self):
        if self._model is not None:
            return
        try:
            from sentence_transformers import SentenceTransformer
            logger.info(f"Loading embedding model: {self.model_name} on {self.device}")
            t0 = time.time()
            self._model = SentenceTransformer(self.model_name, device=self.device)
            try:
                self._model.max_seq_length = MAX_SEQ_LENGTH
            except Exception:  # noqa: BLE001
                pass
            logger.info(f"Model loaded in {time.time() - t0:.1f}s")
        except ImportError:
            raise ImportError("sentence-transformers not installed. Run: pip install sentence-transformers")

    # ── Public API ────────────────────────────────────────────────────────────

    def embed_texts(self, texts: List[str], batch_size: int = DEFAULT_BATCH) -> List[List[float]]:
        """Embed plain passages (used for ingestion and for re-embedding)."""
        if not texts:
            return []
        self._load()
        vecs = self._model.encode(
            [f"{self.prefix}{t}" for t in texts],
            batch_size=batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return [v.tolist() for v in vecs]

    def embed_chunks(self, chunks: List[RawChunk], batch_size: int = DEFAULT_BATCH) -> List[EmbeddedChunk]:
        if not chunks:
            return []
        t0 = time.time()
        vecs = self.embed_texts([c.text for c in chunks], batch_size)
        elapsed = max(time.time() - t0, 1e-6)
        logger.info(f"Embedded {len(chunks)} chunks in {elapsed:.2f}s ({len(chunks)/elapsed:.1f} chunks/s)")
        return [EmbeddedChunk(chunk=c, embedding=v) for c, v in zip(chunks, vecs)]

    def embed_query(self, query: str) -> List[float]:
        self._load()
        return self._model.encode(f"{self.prefix}{query}", normalize_embeddings=True).tolist()

    @property
    def dimension(self) -> int:
        self._load()
        return self._model.get_sentence_embedding_dimension()
