MODEL_NAME = "cross-encoder/ms-marco-MiniLM-L6-v2"


def build_reranker():
    from sentence_transformers import CrossEncoder

    return CrossEncoder(MODEL_NAME, device="cpu")


def rerank_candidates(model, question, candidates, top_k):
    pairs = [(question, item["chunk"]) for item in candidates]
    scores = model.predict(pairs, show_progress_bar=False)
    ranked = sorted(zip(scores, candidates, strict=True), key=lambda pair: pair[0], reverse=True)
    return [{**item, "rerank_score": float(score)} for score, item in ranked[:top_k]]
