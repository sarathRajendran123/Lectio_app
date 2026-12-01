"""
Re-embed every course collection with the model set in EMBEDDING_MODEL.
Run inside the backend container:   python reembed_all.py
Nothing is deleted until all vectors of a collection have been computed.
"""
import time

from vector_db.chroma_client import ChromaCollectionManager
from rag.embedding.bge_embedder import BGEEmbedder

mgr = ChromaCollectionManager.get_instance()
client = mgr._get_client()
emb = BGEEmbedder.get_instance()
print(f"Model: {emb.model_name}  (prefix: {'yes' if emb.prefix else 'no'})")

names = [getattr(c, "name", c) for c in client.list_collections()]
names = [n for n in names if str(n).startswith("course_")]
if not names:
    print("No course collections found.")

for name in names:
    col = client.get_collection(name)
    ids, docs, metas, offset = [], [], [], 0
    while True:
        res = col.get(include=["documents", "metadatas"], limit=1000, offset=offset)
        if not res["ids"]:
            break
        ids += res["ids"]; docs += res["documents"]; metas += res["metadatas"]
        offset += len(res["ids"])
    print(f"{name}: {len(ids)} chunks - embedding...")
    t0 = time.time()
    vecs = emb.embed_texts(docs)
    client.delete_collection(name)
    new = client.get_or_create_collection(name=name, metadata={"hnsw:space": "cosine"})
    for i in range(0, len(ids), 500):
        new.upsert(ids=ids[i:i+500], embeddings=vecs[i:i+500], documents=docs[i:i+500], metadatas=metas[i:i+500])
    print(f"{name}: done in {time.time() - t0:.0f}s, {new.count()} vectors")
print("All collections re-embedded.")
