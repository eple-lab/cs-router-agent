"""되묻기 직전에 LLM이 문의를 한 번 더 읽는다.

하는 일
1. 첫째 라우터가 OTHER이고 되물어야 한다고 볼 때만 LLM을 부른다. 나머지는 그대로 통과시킨다.
2. LLM은 오타를 고쳐 읽고, 되물어야 하는지와 유형을 함께 답한다.
3. 뜻을 알 수 있으면 그 유형으로 바꾸고, 모호하면 첫째 라우터의 판단대로 되묻게 둔다.
4. LLM 호출이 실패해도 되묻기로 둔다. 답을 지어내지 않는다. 채점에서 셀 수 있게 reason에 "호출 실패"를 남긴다.

근거: docs/01-clarify-plan.md 6절 · docs/decisions/0007-recheck-before-clarify.md

이력
2026-12-22  eple  처음 작성 — 오타 문의를 되묻지 않게 다시 확인
2026-12-22  eple  호출 실패를 reason에 남김
2026-12-23  eple  첫 용건(focus)만 다시 확인할 수 있게 함
2026-12-23  eple  세부 기준을 바꿔 쓸 수 있게 함
"""

from __future__ import annotations

import logging

from pydantic import Field

from cs_router.graph import CLARIFY_THRESHOLD
from cs_router.routers import (
    DETAIL_GUIDE, LLM_MODEL, FOCUS_GUIDE, ROUTE_GUIDE, UNCLEAR_GUIDE, Classifier, RouteDecision, inquiry_input,
)

log = logging.getLogger(__name__)

RECHECK_RULES = f"""
[되물어야 하는지 판단]
{UNCLEAR_GUIDE}
[읽는 순서]
1. 소리와 글자 모양이 비슷한 말로 오타를 고쳐 읽는다. 억지로 뜻을 만들지는 않는다.
2. 고쳐 읽은 문장으로 되물어야 하는지 판단한다. 오타가 많다는 이유로 되묻지 않는다.
3. 되묻지 않아도 되면 유형을 고른다.
"""

RECHECK_GUIDE = ROUTE_GUIDE + DETAIL_GUIDE + RECHECK_RULES


class Recheck(RouteDecision):
    corrected: str = Field(description="오타를 고쳐 읽은 문장")
    must_ask: bool = Field(description="고쳐 읽어도 무엇에 대한 문의인지 알 수 없어 되물어야 하는가")


def make_recheck_classifier(first: Classifier, client, model: str = LLM_MODEL,
                            clarify_threshold: float = CLARIFY_THRESHOLD, detail: str = DETAIL_GUIDE) -> Classifier:
    """첫째 라우터 뒤에 확인 단계를 붙인다. 되묻기 직전에만 모델을 한 번 더 부른다."""
    guide = ROUTE_GUIDE + detail + RECHECK_RULES

    def classify(state: dict) -> dict:
        result = first(state)
        if result["route"] != "OTHER" or result.get("unclear", 0.0) < clarify_threshold:
            return result
        try:
            seen = client.responses.parse(
                model=model,
                input=[{"role": "system", "content": guide + (FOCUS_GUIDE if state.get("focus") else "")},
                       {"role": "user", "content": inquiry_input(state)}],
                text_format=Recheck,
            ).output_parsed
        except Exception as error:
            log.warning("다시 확인 실패: %s", type(error).__name__)
            return {**result, "reason": f"{result['reason']} (다시 확인 호출 실패)"}
        if seen is None or seen.must_ask:
            return result
        return {"route": seen.route, "confidence": seen.confidence, "unclear": 0.0,
                "reason": f"다시 확인: '{seen.corrected}' - {seen.reason}"}

    return classify
