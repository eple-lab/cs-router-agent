"""같은 라우터에 여러 번 물어 가장 많이 나온 유형을 고른다.

하는 일
1. 문의 하나를 정해진 횟수만큼 분류한다.
2. 가장 많이 나온 유형을 쓴다. 표가 같으면 먼저 나온 유형을 쓴다.
3. 확신도는 모델이 적은 값이 아니라 득표율이다. reason에 표를 나온 순서대로 남긴다.

근거: docs/decisions/0004-judge-not-adopted.md (같은 라우터도 실행마다 답이 달라짐)

이력
2026-12-22  eple  처음 작성 — 다수결 라우터
"""

from __future__ import annotations

from collections import Counter

from cs_router.routers import Classifier


def make_vote_classifier(classify_once: Classifier, votes: int = 5) -> Classifier:
    """다수결 분류기를 만든다. 문의마다 모델을 votes번 부른다."""
    if votes < 1:
        raise ValueError("투표 횟수는 1 이상이어야 합니다.")

    def classify(state: dict) -> dict:
        routes = [classify_once(state)["route"] for _ in range(votes)]
        route, count = Counter(routes).most_common(1)[0]
        return {"route": route, "confidence": count / votes, "reason": "표: " + ",".join(routes)}

    return classify
