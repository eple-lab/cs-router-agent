"""새 문의와 표현이 비슷한 정답 문의를 찾아 프롬프트 예시로 준다.

하는 일
1. 글자 2~4개 묶음의 TF-IDF로 가까운 문의를 고른다.
2. 가장 비슷한 예시를 맨 뒤에 둔다.
3. 문의 자신은 예시에서 뺀다. 넣으면 정답이 새어 점수가 부풀려진다.

근거: docs/00-mvp-plan.md 4절 "블라인드 예측 파일"

이력
2026-12-22  eple  처음 작성 — 비슷한 예시 고르기
"""

from __future__ import annotations

import re

import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer


def _plain(text: str) -> str:
    return re.sub(r"[\W_]+", "", text).lower()


class SimilarExamples:
    """question -> [(문의, 유형), ...]. 가장 비슷한 예시가 맨 뒤에 온다."""

    def __init__(self, pool: pd.DataFrame, k: int = 24):
        self.pairs = list(zip(pool["question"], pool["route"]))
        self.plain = [_plain(q) for q, _ in self.pairs]
        self.k = k
        self.vectorizer = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), sublinear_tf=True)
        self.matrix = self.vectorizer.fit_transform(q for q, _ in self.pairs)

    def __call__(self, question: str) -> list[tuple[str, str]]:
        scores = (self.matrix @ self.vectorizer.transform([question]).T).toarray().ravel()
        me = _plain(question)
        order = [i for i in scores.argsort(kind="stable")[::-1] if self.plain[i] != me]
        return [self.pairs[i] for i in order[: self.k]][::-1]
