"""Text embeddings of "title | channel" (all-MiniLM-L6-v2, a small pretrained language model, on CPU).
Used for one thing: sorting videos into domains by what similar videos are about."""
import threading
import numpy as np
import db

EMB_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
EMB_DIM = 384

_st, _st_lock = None, threading.Lock()
def _encoder():
    global _st
    with _st_lock:
        if _st is None:
            from sentence_transformers import SentenceTransformer
            _st = SentenceTransformer(EMB_MODEL, device="cpu")
    return _st


def text_of(v):
    return f"{v.get('title') or ''} | {v.get('channel') or ''}"


def embeddings(items):
    """items: list of (key, text) -> {key: vec}; computes and stores missing ones."""
    keys = [k for k, _ in items]
    have = {}
    for i in range(0, len(keys), 900):
        chunk = keys[i:i + 900]
        for r in db.q(f"SELECT id, vec FROM emb WHERE id IN ({','.join('?' * len(chunk))})", chunk):
            # stored as float16 (half the size; plenty for similarity); older rows are float32
            dt = np.float16 if len(r["vec"]) == EMB_DIM * 2 else np.float32
            have[r["id"]] = np.frombuffer(r["vec"], dtype=dt).astype(np.float32)
    todo = [(k, t) for k, t in items if k not in have]
    if todo:
        vecs = _encoder().encode([t for _, t in todo], batch_size=128, normalize_embeddings=True,
                                 show_progress_bar=False).astype(np.float32)
        with db.conn() as c:
            c.executemany("INSERT OR REPLACE INTO emb VALUES (?,?)",
                          [(k, v.astype(np.float16).tobytes()) for (k, _), v in zip(todo, vecs)])
        have.update({k: v for (k, _), v in zip(todo, vecs)})
    return have
