"""Live mode: the four checks start at the same time. Each model must be loaded once per process, not once
per check (five copies of BGE-M3 ran a laptop out of memory: "memory allocation ... failed")."""
import sys
import threading
import time
import types

from rag.embedding.bge_embedder import BGEEmbedder
from rag.retrieval.reranker import CrossEncoderReranker


def _fake_library(monkeypatch, loads):
    def slow_model(*args, **kwargs):
        loads.append(args[0] if args else kwargs.get('model_name_or_path'))
        time.sleep(.2)                      # long enough for every thread to arrive while the first one loads
        return object()
    fake = types.ModuleType('sentence_transformers')
    fake.SentenceTransformer = slow_model
    fake.CrossEncoder = slow_model
    monkeypatch.setitem(sys.modules, 'sentence_transformers', fake)


def _together(target, n=6):
    start = threading.Barrier(n)
    def run():
        start.wait(); target()
    threads = [threading.Thread(target=run) for _ in range(n)]
    for t in threads: t.start()
    for t in threads: t.join()


def test_the_embedding_model_is_loaded_once_when_the_checks_start_together(monkeypatch):
    loads = []
    _fake_library(monkeypatch, loads)
    monkeypatch.setattr(BGEEmbedder, '_instance', None)
    _together(lambda: BGEEmbedder.get_instance()._load())
    assert len(loads) == 1, loads
    assert BGEEmbedder.get_instance()._model is not None


def test_the_reranker_is_loaded_once_when_the_checks_start_together(monkeypatch):
    loads = []
    _fake_library(monkeypatch, loads)
    monkeypatch.setattr(CrossEncoderReranker, '_instance', None)
    _together(lambda: CrossEncoderReranker.get_instance()._load())
    assert len(loads) == 1, loads
