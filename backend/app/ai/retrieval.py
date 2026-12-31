from __future__ import annotations

import math
import os
from typing import Sequence

import httpx
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from .schemas import SourceSegment


def _gemini_embedding(text: str, task_type: str) -> list[float]:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Gemini embedding credentials are not configured.")
    model = os.getenv("GEMINI_EMBEDDING_MODEL", "gemini-embedding-001")
    response = httpx.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:embedContent",
        params={"key": api_key},
        json={
            "model": f"models/{model}",
            "content": {"parts": [{"text": text[:12000]}]},
            "taskType": task_type,
            "outputDimensionality": 768,
        },
        timeout=30.0,
    )
    response.raise_for_status()
    return response.json()["embedding"]["values"]


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    return dot / (left_norm * right_norm) if left_norm and right_norm else 0.0


def retrieve_relevant_segments(
    query: str,
    segments: list[SourceSegment],
    top_k: int = 8,
) -> tuple[list[SourceSegment], str, list[str]]:
    """Top-k retrieval for long inputs; verify all returned quotations against full source segments."""
    if not segments:
        return [], "no_sources", []
    total_chars = sum(len(segment.text) for segment in segments)
    if len(segments) <= 4 and total_chars <= 10000:
        return segments, "all_short_sources", []

    warnings: list[str] = []
    if os.getenv("GEMINI_API_KEY") and len(segments) <= 20:
        try:
            query_vector = _gemini_embedding(query, "RETRIEVAL_QUERY")
            ranked = []
            for segment in segments:
                vector = _gemini_embedding(segment.text, "RETRIEVAL_DOCUMENT")
                ranked.append((_cosine(query_vector, vector), segment))
            ranked.sort(key=lambda item: item[0], reverse=True)
            return [segment for _, segment in ranked[:top_k]], "gemini_embedding_cosine", warnings
        except Exception as exc:
            warnings.append(f"Gemini embedding retrieval unavailable ({type(exc).__name__}); lexical retrieval used.")

    try:
        corpus = [query] + [segment.text for segment in segments]
        matrix = TfidfVectorizer(ngram_range=(1, 2), stop_words="english").fit_transform(corpus)
        scores = cosine_similarity(matrix[0:1], matrix[1:]).ravel()
        indices = scores.argsort()[::-1][:top_k]
        return [segments[int(index)] for index in indices if scores[int(index)] > 0], "tfidf_cosine_fallback", warnings
    except ValueError:
        warnings.append("Source retrieval found no lexical overlap; the first source segments were retained.")
        return segments[:top_k], "source_order_fallback", warnings
