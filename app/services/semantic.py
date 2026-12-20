"""Semantic layer: scores a ticket's MEANING against category descriptions.

It does not replace the keyword classifier. hybrid.py combines the two.

Design
  * One model, loaded ONCE per process (get_scorer caches the result, including
    a failure, so a missing model is not retried for every ticket).
  * The model is loaded from a LOCAL folder (SEMANTIC_MODEL_PATH) with
    local_files_only=True, so the app never downloads anything at runtime.
  * sentence-transformers is imported inside the loader, so the app and its
    tests still run when it is not installed. Then the semantic layer reports
    itself as unavailable and the keyword classifier is used alone.
  * Similarity is cosine similarity. Vectors are normalised once, so the dot
    product is the cosine.
"""
from __future__ import annotations

import math
import os
import threading
from typing import Callable

MODEL_PATH_ENV = "SEMANTIC_MODEL_PATH"
ENABLED_ENV = "SEMANTIC_ENABLED"

# Several descriptions per category; a ticket's score for a category is the best match.
# "Account Access" from the brief is the project's "account" category.
CATEGORY_DESCRIPTIONS: dict[str, list[str]] = {
    "security": [
        "Someone other than the customer has taken over or accessed their account, copied or exposed their passwords, or changed their settings without permission.",
        "A customer's money or files were taken, locked or moved without their approval, possibly through a scam or a ransom demand.",
        "A fraudster is impersonating the company or a colleague to trick the customer into giving codes, passwords or card details.",
    ],
    "account": [
        "The customer cannot get into their account: forgotten password, locked out, reset email not arriving, or wrong login details.",
        "The customer wants to change profile details such as their email address, phone number or name, or manage team members and access.",
        "The customer wants to close, merge or remove an account or its data.",
    ],
    "billing": [
        "A question or complaint about charges, invoices, receipts, refunds, subscription plans, renewals, prices or coupons.",
        "The customer was charged the wrong amount, or was charged more than once for a purchase or plan.",
    ],
    "technical": [
        "The software is not working: an error, crash, freeze, slow page, broken feature, failed upload or export, or missing data in the app.",
        "A feature or integration stopped behaving as expected after an update, such as notifications, syncing or search results.",
    ],
    "other": [
        "A general message that is not a problem report: thanks, praise, a feature suggestion, an opening-hours question or a partnership enquiry.",
        "A complaint about the behaviour of a staff member, or a message too unclear to tell what the customer needs.",
    ],
}


def _normalise(vectors: list[list[float]]) -> list[list[float]]:
    out = []
    for v in vectors:
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        out.append([x / norm for x in v])
    return out


class SemanticScorer:
    """Scores text against category descriptions by cosine similarity.

    `encode` maps a list of strings to a list of vectors. In production it wraps
    the sentence-transformer; in tests it is a stand-in."""

    def __init__(self, encode: Callable[[list[str]], list[list[float]]],
                 descriptions: dict[str, list[str]] | None = None) -> None:
        self._encode = encode
        labels, texts = [], []
        for category, descs in (descriptions or CATEGORY_DESCRIPTIONS).items():
            for d in descs:
                labels.append(category)
                texts.append(d)
        self._labels = labels
        self._vectors = _normalise(self._encode(texts))

    def score(self, text: str) -> dict[str, float]:
        """Best cosine similarity per category, rounded to 4 places."""
        query = _normalise(self._encode([text]))[0]
        best: dict[str, float] = {}
        for label, vec in zip(self._labels, self._vectors):
            sim = sum(a * b for a, b in zip(query, vec))
            best[label] = max(best.get(label, -1.0), sim)
        return {k: round(v, 4) for k, v in best.items()}


# ----------------------------------------------------------------- loading
_lock = threading.Lock()
_scorer: SemanticScorer | None = None
_status: str | None = None          # None = not tried yet; otherwise a human-readable state
load_count = 0                      # how many times the model was actually loaded (tests check this)


def _load_default() -> SemanticScorer:
    """Load the local sentence-transformer. Raises if it cannot be used."""
    if os.environ.get(ENABLED_ENV, "1") == "0":
        raise RuntimeError(f"disabled by {ENABLED_ENV}=0")
    path = os.environ.get(MODEL_PATH_ENV, "").strip()
    if not path:
        raise RuntimeError(f"set {MODEL_PATH_ENV} to the local model folder")
    if not os.path.isdir(path):
        raise FileNotFoundError(f"model folder not found: {path}")
    from sentence_transformers import SentenceTransformer  # imported lazily on purpose

    model = SentenceTransformer(path, local_files_only=True)

    def encode(texts: list[str]) -> list[list[float]]:
        return [[float(x) for x in vec] for vec in model.encode(texts)]

    return SemanticScorer(encode)


def get_scorer() -> tuple[SemanticScorer | None, str]:
    """Return (scorer, status). Loads on first call only; a failure is cached too."""
    global _scorer, _status, load_count
    with _lock:
        if _status is None:
            try:
                _scorer = _load_default()
                load_count += 1
                _status = "semantic layer loaded"
            except Exception as exc:  # any failure -> keyword-only operation, never a crash
                _scorer = None
                _status = f"semantic layer unavailable ({type(exc).__name__}: {exc})"
    return _scorer, _status
