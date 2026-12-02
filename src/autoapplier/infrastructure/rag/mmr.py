import math


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def mmr_select(
    relevance: list[float], vectors: list[list[float]], k: int, lambda_mult: float = 0.7
) -> list[int]:
    """Maximal Marginal Relevance. Devuelve índices (en orden de selección).

    `relevance[i]` = similitud de la consulta con el candidato i.
    """
    if not relevance:
        return []
    remaining = list(range(len(relevance)))
    selected: list[int] = []
    while remaining and len(selected) < k:
        best, best_score = remaining[0], -math.inf
        for i in remaining:
            redundancy = max((_cosine(vectors[i], vectors[j]) for j in selected), default=0.0)
            score = lambda_mult * relevance[i] - (1 - lambda_mult) * redundancy
            if score > best_score:
                best, best_score = i, score
        selected.append(best)
        remaining.remove(best)
    return selected
