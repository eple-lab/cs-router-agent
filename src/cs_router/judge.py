"""두 라우터의 답이 갈린 문의만 상위 모델이 다시 고른다.

하는 일
1. 첫째와 둘째 라우터로 같은 문의를 분류한다.
2. 답이 같으면 그 유형을 쓰고, 다르면 재판정 라우터를 한 번 더 부른다.
3. reason에 어느 길로 정했는지 남긴다. 재판정에게 앞의 두 답은 알려 주지 않는다.

근거: docs/00-mvp-plan.md 4절 "블라인드 예측 파일"

이력
2026-12-22  eple  처음 작성 — 답이 갈린 문의 재판정
"""

from __future__ import annotations

from cs_router.routers import Classifier


def make_judge_classifier(first: Classifier, second: Classifier, judge: Classifier) -> Classifier:
    """재판정 분류기를 만든다. 답이 같으면 모델을 두 번, 다르면 세 번 부른다."""

    def classify(state: dict) -> dict:
        a, b = first(state), second(state)
        if a["route"] == b["route"]:
            return {**a, "confidence": min(a["confidence"], b["confidence"]), "reason": f"일치: {a['reason']}"}
        c = judge(state)
        return {**c, "reason": f"재판정({a['route']} / {b['route']}): {c['reason']}"}

    return classify
