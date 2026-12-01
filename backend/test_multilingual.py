"""Checks that German questions find English passages and the other way round. Run: python test_multilingual.py"""
import numpy as np
from rag.embedding.bge_embedder import BGEEmbedder

emb = BGEEmbedder.get_instance()
print("Model:", emb.model_name)
cases = [
    ("Was ist ein neuronales Netz?",
     "A neural network is a model made of layers of connected units that learn from data.",
     "The cafeteria opens at noon on Fridays."),
    ("What is backpropagation?",
     "Backpropagation berechnet die Gradienten des Fehlers rückwärts durch alle Schichten des Netzes.",
     "Die Mensa öffnet freitags um zwölf Uhr."),
    ("Wie funktioniert Reinforcement Learning?",
     "Reinforcement learning trains an agent by rewarding good actions in an environment.",
     "The library is closed on public holidays."),
]
ok = 0
for q, good, bad in cases:
    qv = np.array(emb.embed_query(q)); g, b = np.array(emb.embed_texts([good, bad]))
    sg, sb = float(qv @ g), float(qv @ b)
    flag = sg > sb
    ok += flag
    print(f"{'PASS' if flag else 'FAIL'}  related={sg:.2f}  unrelated={sb:.2f}  | {q}")
print(f"{ok}/{len(cases)} passed")
