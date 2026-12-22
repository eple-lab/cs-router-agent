"""문의 한 건을 명령줄에서 에이전트로 처리해 보여 준다.

하는 일
1. uv run python -m cs_router "배송비 얼마예요?"로 실행한다.
2. 기본 라우터는 Decisions API + 비슷한 예시 + 세부 기준 + 용건 나누기다. 애매하면 확신도가 내려가 이관된다.
3. 유형, 처리, 확신도, 답변을 출력한다. --chat이면 되물은 뒤 답을 이어받는다.
4. 어드민 데이터가 있으면 조회해 답한다. --orders로 이 고객의 주문번호를 준다. 없으면 주문은 조회하지 못한다.
5. --no-answer면 답변 모델을 부르지 않고 유형과 처리까지만 본다. 처리 기준은 답변할 때와 같다.

근거: docs/decisions/0003-router-choice.md

이력
2026-12-22  eple  처음 작성 — 명령줄 실행
2026-12-22  eple  되묻기와 대화 모드(--chat) 추가
2026-12-22  eple  어드민 조회(--orders) 추가
2026-12-22  eple  --no-answer도 어드민 데이터를 보고 처리를 정하게 고침
2026-12-22  eple  용건 나누기를 기본으로 켬
"""

import argparse
import sys
from pathlib import Path

from cs_router.admin import Admin, load_admin
from cs_router.conversation import Conversation
from cs_router.data import load_hard, load_labeled
from cs_router.factory import ROUTER_NAMES, make_classifier, make_client, pick_examples
from cs_router.graph import DEFAULT_THRESHOLD, build_agent
from cs_router.lookup_answer import make_lookup_answer


def show(state: dict) -> None:
    """처리 결과를 사람이 읽게 출력한다."""
    print(f"[{state['route']} / {state['action']} / 확신도 {state['confidence']:.2f}] {state['reason']}")
    if "needs_lookup" in state:
        print("고객에게 더 물음:", "예" if state["needs_lookup"] else "아니요")
    for x in state.get("lookups", []):
        print("조회:", x["name"], x["args"], "실패" if "error" in x["result"] else "성공")
    print(state["message"] or "(답변 생성 안 함)")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdin.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="고객 문의 한 건을 처리합니다.")
    parser.add_argument("question", nargs="?")
    parser.add_argument("--chat", action="store_true", help="이어서 대화한다. 빈 줄을 넣으면 끝난다")
    parser.add_argument("--router", choices=ROUTER_NAMES, default="decision")
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    parser.add_argument("--no-answer", action="store_true", help="분류와 처리 판단까지만 한다 (rule이면 키가 필요 없음)")
    parser.add_argument("--orders", default="", help="이 고객의 주문번호. 쉼표로 나눈다. 예: O-1001,O-1002")
    args = parser.parse_args()
    if not args.chat and args.question is None:
        parser.error("문의를 적거나 --chat을 붙여 주세요.")

    answer = admin = None
    orders = [o.strip() for o in args.orders.split(",") if o.strip()]
    if args.no_answer:
        try:
            admin = Admin(load_admin(), orders)  # 있으면 애매한 문의의 처리가 답변할 때와 같아진다
        except ValueError:
            pass  # 데이터 없이도 분류는 해 볼 수 있다
    else:
        manual = Path("data/policy_modumall.md")
        if not manual.exists():
            raise SystemExit("매뉴얼이 없습니다. 먼저 uv run python scripts/download_data.py 를 실행해 주세요.")
        try:
            admin = Admin(load_admin(), orders)
        except ValueError as error:
            raise SystemExit(f"{error} 먼저 uv run python scripts/download_data.py 를 실행해 주세요.")
        answer = make_lookup_answer(make_client(), manual.read_text(encoding="utf-8-sig"))
    examples = ()
    if args.router != "rule":
        try:
            examples = pick_examples("similar", load_labeled(), load_hard())
        except ValueError as error:
            raise SystemExit(f"{error} 먼저 uv run python scripts/download_data.py 를 실행해 주세요.")
    agent = build_agent(make_classifier(args.router, examples, detail=True, clarify=args.router == "decision", intent=args.router == "decision"), answer, args.threshold)
    talk = Conversation(agent, admin)
    if args.chat:
        text = args.question
        while True:
            text = text if text is not None else input("고객: ")
            if not text.strip():
                return
            try:
                show(talk.say(text))
            except ValueError as error:
                print(error)
            text = None
    try:
        show(talk.say(args.question))
    except ValueError as error:
        raise SystemExit(str(error))


if __name__ == "__main__":
    main()
