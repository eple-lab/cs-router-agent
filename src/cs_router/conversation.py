"""되물은 뒤 고객의 답을 앞 문의와 이어 준다.

하는 일
1. 직전에 되물었으면(CLARIFY 또는 상품명·주문번호 요청) 앞 문의, 되물은 말, 답을 한 글로 합친다.
2. 합친 글을 처음부터 다시 분류하게 하고, 이미 되물었다는 표시(followed_up)를 함께 넘긴다.
3. 되묻지 않고 끝났으면 다음 말은 새 문의로 본다.
4. 대화를 파일에 저장하지 않는다. 객체가 살아 있는 동안만 기억한다.

근거: docs/01-clarify-plan.md 2절

이력
2026-12-22  eple  처음 작성 — 대화 이어받기
"""

from __future__ import annotations

from cs_router.graph import check_question


class Conversation:
    """고객 한 명과의 대화. 고객마다 따로 만든다."""

    def __init__(self, agent):
        self.agent = agent
        self._pending: tuple[str, str] | None = None  # (앞 문의, 되물은 말)

    def say(self, text: str) -> dict:
        """고객의 말 한 번을 처리한다. 빈 말이나 너무 긴 말은 ValueError이고, 되물은 상태는 그대로 남는다."""
        text = check_question(text)
        if self._pending:
            first, asked = self._pending
            question = f"처음 문의: {first}\n상담원이 되물은 말: {asked}\n고객의 답: {text}"
            state = self.agent.invoke({"question": question, "followed_up": True})
        else:
            state = self.agent.invoke({"question": text, "followed_up": False})
        asked_back = state["action"] == "CLARIFY" or (state["action"] == "HANDLE" and state.get("needs_lookup", False))
        self._pending = (text, state["message"]) if asked_back else None
        return state
