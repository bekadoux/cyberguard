"""Small, non-executable JSON model format; no ML runtime dependency."""

import json
import math
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

MAX_FEATURES = 30000
MAX_TEXT = 10000


def normalize(text: str) -> str:
    return ' '.join(unicodedata.normalize('NFKC', text).casefold().split())


def features(text: str) -> Counter[str]:
    text = normalize(text)
    return Counter(text[i : i + n] for n in (3, 4, 5) for i in range(len(text) - n + 1))


@dataclass(frozen=True)
class Classifier:
    version: str
    threshold: float
    high_threshold: float
    intercept: float
    weights: dict[str, tuple[float, float]]  # feature -> (IDF, coefficient)

    @classmethod
    def load(cls, path: str) -> 'Classifier':
        with Path(path).open('rb') as stream:
            raw = stream.read(8 * 1024 * 1024 + 1)
        if len(raw) > 8 * 1024 * 1024:
            raise ValueError('artifact too large')
        data = json.loads(raw)
        if (
            not isinstance(data, dict)
            or data.get('format') != 'cg-char-tfidf-linear-v1'
            or data.get('data_kind') != 'genuine_intake'
        ):
            raise ValueError('unsupported or non-genuine artifact')
        if data['high_threshold'] is None:
            raise ValueError('high threshold not established')
        t, high, intercept = (
            float(data[k]) for k in ('threshold', 'high_threshold', 'intercept')
        )
        version = data['version']
        if not (
            0 < t < high <= 1
            and math.isfinite(intercept)
            and isinstance(version, str)
            and version.strip()
            and len(version) <= 100
            and '\x00' not in version
        ):
            raise ValueError('invalid artifact metadata')
        weights = data['weights']
        if not isinstance(weights, dict) or not 1 <= len(weights) <= MAX_FEATURES:
            raise ValueError('invalid vocabulary')
        checked = {}
        for key, pair in weights.items():
            if not isinstance(pair, list) or len(pair) != 2:
                raise ValueError('invalid weight pair')
            idf, coef = map(float, pair)
            # The training transform uses smoothed IDF: 1 + log((1 + n) / (1 + df)).
            if not (
                3 <= len(key) <= 5
                and math.isfinite(idf)
                and idf >= 1
                and math.isfinite(coef)
            ):
                raise ValueError('invalid weight')
            checked[key] = (idf, coef)
        return cls(version, t, high, intercept, checked)

    def score(self, text: str) -> float | None:
        if len(text) > MAX_TEXT:
            return None
        values = [
            (count * self.weights[key][0], self.weights[key][1])
            for key, count in features(text).items()
            if key in self.weights
        ]
        if not values:
            return None  # no vocabulary overlap, never score on intercept alone
        norm = math.sqrt(sum(x * x for x, _ in values))
        if not math.isfinite(norm) or norm == 0:
            raise ValueError('invalid feature norm')
        z = self.intercept + sum(x * coef for x, coef in values) / norm
        if not math.isfinite(z):
            raise ValueError('invalid classifier logit')
        return 1 / (1 + math.exp(-z)) if z >= 0 else math.exp(z) / (1 + math.exp(z))
