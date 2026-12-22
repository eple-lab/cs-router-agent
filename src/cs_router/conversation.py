"""되물은 뒤 고객의 답을 앞 문의와 이어 준다.

하는 일
1. 직전에 되물었으면(CLARIFY 또는 상품명·주문번호 요청) 앞 문의, 되물은 말, 답을 한 글로 합친다.
2. 합친 글을 처음부터 다시 분류하게 하고, 이미 되물었다는 표시(followed_up)를 함께 넘긴다.
3. 되묻지 않고 끝났으면 다음 말은 새 문의로 보고, 최근 대화 4번을 참고로 함께 넘긴다.
4. 어드민 조회는 대화마다 따로 받는다. 이 대화에 허용된 주문만 볼 수 있다.
5. 대화를 파일에 저장하지 않는다. 객체가 살아 있는 동안만 기억한다.

근거: docs/01-clarify-plan.md 2절 · docs/02-admin-lookup-plan.md

이력
2026-12-22  eple  처음 작성 — 대화 이어받기
2026-12-22  eple  최근 대화 기억과 어드민 조회 추가
"""

from __future__ import annotations

from cs_router.graph import check_question

MAX_HISTORY = 4  # 기억하는 주고받기 수


class Conversation:
    """고객 한 명과의 대화. 고객마다 따로 만든다."""

    def __init__(self, agent, admin=None):
        self.agent = agent
        self.admin = admin
        self._last_route = ""
        self._history: list[tuple[str, str]] = []  # (고객의 말, 답)
        self._pending: tuple[str, str] | None = None  # (앞 문의, 되물은 말)

    def say(self, text: str) -> dict:
        """고객의 말 한 번을 처리한다. 빈 말이나 너무 긴 말은 ValueError이고, 되물은 상태는 그대로 남는다."""
        text = check_question(text)
        if self._pending:
            first, asked = self._pending
            question = f"처음 문의: {first}\n상담원이 되물은 말: {asked}\n고객의 답: {text}"
        else:
            first, question = "", text
        inputs = {"question": question, "followed_up": bool(self._pending)}
        if self._history:
            inputs["history"] = "\n".join(f"고객: {said}\n상담원: {reply}" for said, reply in self._history)
        if self._last_route:
            inputs["last_route"] = self._last_route
        if self.admin is not None:
            inputs["admin"] = self.admin
        state = self.agent.invoke(inputs)
        asked_back = state["action"] == "CLARIFY" or (state["action"] == "HANDLE" and state.get("needs_lookup", False))
        self._pending = (f"{first} / {text}" if first else text, state["message"]) if asked_back else None
        self._last_route = state["route"] if state["route"] != "OTHER" else self._last_route
        self._history = (self._history + [(text, state["message"] or "")])[-MAX_HISTORY:]
        return state
