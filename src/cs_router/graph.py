"""문의 처리 흐름 classify -> gate -> answer를 LangGraph로 잇는다.

하는 일
1. 유형이 OTHER이고 무엇에 대한 문의인지 알 수 없으면 CLARIFY로 한 번만 되묻고, 이미 되물었으면 ESCALATE로 보낸다.
2. 확신도가 기준보다 낮으면 ESCALATE, 유형이 OTHER면 OUT_OF_SCOPE, 나머지는 HANDLE로 정한다.
3. HANDLE일 때만 답변을 쓴다.
4. 모델 호출이 실패하면 오류 내용을 숨기고 상담원 이관으로 보낸다.
5. 실제 상담원 시스템에는 연결하지 않는다. 안내 문장까지만 만든다.

근거: docs/00-mvp-plan.md 3절 · docs/01-clarify-plan.md 2절

이력
2026-12-22  eple  처음 작성 — 문의 처리 그래프
2026-12-22  eple  모호한 문의를 되묻는 CLARIFY 추가
"""

from __future__ import annotations

import logging
import re
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from cs_router.routers import MAX_QUESTION_CHARS, Classifier

log = logging.getLogger(__name__)

DEFAULT_THRESHOLD = 0.5
CLARIFY_THRESHOLD = 0.6  # 조정용과 어려운 문의에서 정했다
ESCALATE_MESSAGE = "정확한 확인을 위해 상담원에게 연결해 드리겠습니다."
OUT_OF_SCOPE_MESSAGE = "모두몰 고객센터에서 확인하기 어려운 문의입니다. 상품, 주문, 배송, 교환·반품 문의라면 조금 더 자세히 적어 주세요."

LOOKUP_ESCALATE_MESSAGE = "알려 주신 내용은 상담원이 직접 확인해야 합니다. 상담원에게 연결해 드리겠습니다."

# 문의에 남은 단서로 되묻는 말을 고른다. 위에서부터 처음 걸린 것을 쓴다.
CLARIFY_MESSAGES = [
    (r"환불|반품|교환", "교환·반품·환불의 어떤 점이 궁금하신가요? 신청 방법, 비용, 진행 상황처럼 조금 더 알려 주세요."),
    (r"배송|택배", "배송의 어떤 점이 궁금하신가요? 배송비, 도착 예정일, 배송 조회처럼 조금 더 알려 주세요."),
    (r"얼마|금액|가격", "어떤 금액이 궁금하신가요? 상품 가격, 배송비, 반품비처럼 조금 더 알려 주세요."),
    (r"언제", "어떤 일정이 궁금하신가요? 배송 도착, 환불 입금, 재입고처럼 조금 더 알려 주세요."),
]
CLARIFY_DEFAULT = "어떤 도움이 필요하신가요? 주문, 상품, 배송, 교환·반품 중 무엇에 대한 문의인지 조금 더 알려 주세요."


def clarify_message(question: str) -> str:
    """되묻는 말을 고른다. 모델이 쓰지 않으므로 없는 약속이 나가지 않는다."""
    return next((text for pattern, text in CLARIFY_MESSAGES if re.search(pattern, question)), CLARIFY_DEFAULT)


class RouterState(TypedDict, total=False):
    question: str
    route: str
    confidence: float
    reason: str
    unclear: float
    followed_up: bool
    action: str
    message: str | None
    needs_lookup: bool


def check_question(question: object) -> str:
    """모델을 부르기 전에 입력을 검사한다."""
    if not isinstance(question, str) or not question.strip():
        raise ValueError("문의 내용이 비어 있습니다.")
    if len(question) > MAX_QUESTION_CHARS:
        raise ValueError(f"문의는 {MAX_QUESTION_CHARS}자까지 쓸 수 있습니다.")
    return question.strip()


def make_gate(threshold: float = DEFAULT_THRESHOLD, clarify_threshold: float = CLARIFY_THRESHOLD):
    """뜻을 알 수 있는지, 확신도, 유형 순서로 본다.

    유형을 고를 수 있으면 상품명이 없어도 되묻지 않는다. 상품명은 answer가 묻는다.
    unclear를 주지 않는 라우터는 되묻지 않는다.
    """

    def gate(state: RouterState) -> dict:
        if state["route"] == "OTHER" and state.get("unclear", 0.0) >= clarify_threshold:
            if state.get("followed_up"):
                return {"action": "ESCALATE", "message": ESCALATE_MESSAGE}
            return {"action": "CLARIFY", "message": clarify_message(state["question"])}
        if state["confidence"] < threshold:
            return {"action": "ESCALATE", "message": ESCALATE_MESSAGE}
        if state["route"] == "OTHER":
            return {"action": "OUT_OF_SCOPE", "message": OUT_OF_SCOPE_MESSAGE}
        return {"action": "HANDLE", "message": None}

    return gate


def build_agent(classify: Classifier, answer=None, threshold: float = DEFAULT_THRESHOLD,
                clarify_threshold: float = CLARIFY_THRESHOLD):
    """그래프를 만든다. answer가 없으면 분류와 처리 판단까지만 한다."""

    def safe_classify(state: RouterState) -> dict:
        try:
            return classify(state)
        except Exception as error:  # 고객에게는 내부 오류를 보이지 않고 상담원에게 넘긴다
            log.warning("분류 실패: %s", type(error).__name__)
            return {"route": "OTHER", "confidence": 0.0, "reason": "분류 호출 실패"}

    def safe_answer(state: RouterState) -> dict:
        try:
            result = answer(state)
            if result.get("needs_lookup") and state.get("followed_up"):  # 두 번 되묻지 않는다
                return {**result, "action": "ESCALATE", "message": LOOKUP_ESCALATE_MESSAGE}
            return result
        except Exception as error:
            log.warning("답변 실패: %s", type(error).__name__)
            return {"action": "ESCALATE", "message": ESCALATE_MESSAGE}

    graph = StateGraph(RouterState)
    graph.add_node("classify", safe_classify)
    graph.add_node("gate", make_gate(threshold, clarify_threshold))
    graph.add_edge(START, "classify")
    graph.add_edge("classify", "gate")
    if answer is None:
        graph.add_edge("gate", END)
    else:
        graph.add_node("answer", safe_answer)
        graph.add_conditional_edges(
            "gate", lambda s: "answer" if s["action"] == "HANDLE" else END, ["answer", END]
        )
        graph.add_edge("answer", END)
    return graph.compile()


def ask(agent, question: str) -> dict:
    """문의 한 건을 검사한 뒤 처리한다."""
    return agent.invoke({"question": check_question(question)})
