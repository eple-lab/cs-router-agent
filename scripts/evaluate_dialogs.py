"""어드민 조회 대화를 정답셋으로 채점한다.

하는 일
1. uv run python scripts/evaluate_dialogs.py로 조정용 17개를 채점한다. 평가용은 --final을 붙여 한 번만 연다. 새로 만든 대화는 --set new다. --set action, cost, fee는 고객의 말만 있어 채점하지 않고 답변만 남긴다.
2. 차례마다 처리, 조회 도구와 대상, 꼭 들어갈 값(must), 나오면 안 되는 값(forbid)을 본다. 처리 요청이라 상담원에게 넘긴 답은 내용이 맞으면 ANSWER로 인정한다. 한 차례라도 틀리면 그 대화는 틀린 것이다.
3. 날짜는 2026-08-24와 8월 24일을, 숫자는 100,000과 10만을 같은 값으로 본다. 띄어쓰기는 무시한다. "불가|어렵"처럼 |로 나눈 값은 하나만 있으면 된다.
4. 앞 차례의 답은 정답이 아니라 에이전트가 실제로 한 답을 쓴다.
5. 매뉴얼 v2.0과 기대 행동이 다른 대화는 채점 전에 정한 목록(excluded)대로 뺀다.
6. 허용한 주문은 그 대화의 고객이 말한 주문번호다. 결과는 outputs/에 저장한다.
7. --no-answer면 답변 모델을 부르지 않고 유형과 처리만 본다. 앞 차례의 답은 정답 예시로 채운다. 답변 단계에서 정해질 수 있는 처리는 맞고 틀림을 정하지 않고 "보류"로 센다.

근거: docs/02-admin-lookup-plan.md 4절

이력
2026-12-22  eple  처음 작성 — 대화 채점
2026-12-22  eple  새 평가 대화(--set new)와 여러 표현 허용 추가
2026-12-22  eple  답변 없이 유형과 처리만 보는 --no-answer 추가
2026-12-22  eple  에이전트와 같게 용건 나누기를 켬
2026-12-23  eple  비용 안내 새 대화(--set fee) 추가
"""

import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from cs_router.admin import Admin, load_admin
from cs_router.conversation import Conversation
from cs_router.data import load_hard, load_labeled
from cs_router.factory import make_classifier, make_client, pick_examples
from cs_router.graph import build_agent
from cs_router.lookup_answer import make_lookup_answer

GOAL = 13


def plain(text: str) -> str:
    """비교하기 쉽게 날짜, 숫자, 띄어쓰기를 맞춘다."""
    text = re.sub(r"(?<=\d),(?=\d{3})", "", text)
    text = re.sub(r"(\d+)\s*만(?=\s*원)", lambda m: str(int(m[1]) * 10_000), text)
    text = re.sub(r"(?:20\d\d-|20\d\d년\s*)?0?(\d{1,2})(?:-|월\s*)0?(\d{1,2})(?!\d)일?", r"\1월\2일", text)
    return re.sub(r"\s+", "", text)


def has(message: str, value: str) -> bool:
    """숫자만 있는 값은 더 긴 숫자의 일부로 맞히지 않게 한다."""
    message, value = plain(message), plain(value)
    if value.isdigit():
        return re.search(rf"(?<!\d){value}(?!\d)", message) is not None
    return value in message


def grade(state: dict, want: dict) -> list[str]:
    """틀린 점을 모은다. 비어 있으면 맞은 것이다."""
    if not want:
        return []
    message, problems = state["message"] or "", []
    asked = state["action"] == "CLARIFY" or (state["action"] == "HANDLE" and state.get("needs_lookup", False))
    handed = state["action"] == "ESCALATE" and state.get("needs_action", False)
    right = {
        "ASK": asked,
        "ANSWER": (state["action"] == "HANDLE" and not asked) or handed,
        "CONFIRM": state["action"] == "HANDLE" or handed,
        "OUT_OF_SCOPE": state["action"] == "OUT_OF_SCOPE",
        "ESCALATE": state["action"] == "ESCALATE",
    }[want["action"]]
    if not right:
        problems.append(f"처리: {want['action']} 기대, {state['action']}{'(되물음)' if asked else ''}")
    done = [x for x in state.get("lookups", []) if "error" not in x["result"]]
    for tool in want.get("tools") or []:
        if tool == "escalate_to_agent":  # 이관은 도구가 아니라 처리로 본다
            continue
        target = {k: v for k, v in (want.get("tool_args") or {}).get(tool, {}).items() if k in ("product_id", "order_id")}
        if not any(x["name"] == tool and all(x["result"].get(k) == v for k, v in target.items()) for x in done):
            problems.append(f"도구: {tool} {target} 없음")
    problems += [f"빠진 값: {v}" for v in want.get("must") or [] if not any(has(message, x) for x in v.split("|"))]
    problems += [f"나온 값: {v}" for v in want.get("forbid") or [] if has(message, v)]
    return problems


def grade_handling(action: str, want: str) -> str:
    """답변을 쓰기 전의 처리만 보고 맞음, 틀림, 보류를 정한다.

    이관과 범위 밖은 조회한 뒤 답변 단계에서도 정해지므로, HANDLE이면 아직 알 수 없다.
    """
    if want in ("ESCALATE", "OUT_OF_SCOPE") and action == "HANDLE":
        return "보류"
    right = {"ASK": ("HANDLE", "CLARIFY"), "ANSWER": ("HANDLE",), "CONFIRM": ("HANDLE",)}.get(want, (want,))
    return "맞음" if action in right else "틀림"


def run_without_answer(case: dict, classify, admin) -> dict:
    """대화 하나를 답변 없이 돌린다. 앞 차례의 답 자리에는 정답 예시를 넣는다."""
    expect: dict = {}

    def stand_in(state: dict) -> dict:
        return {"message": expect.get("reference", ""), "needs_lookup": expect.get("action") == "ASK"}

    talk, steps = Conversation(build_agent(classify, stand_in), admin), []
    for customer, agent_turn in zip(case["turns"][::2], case["turns"][1::2]):
        expect = agent_turn["expect"]
        state = talk.say(customer["text"])
        want = expect.get("action", "")
        steps.append({"customer": customer["text"], "route": state["route"], "action": state["action"], "want": want,
                      "confidence": state["confidence"], "reason": state["reason"],
                      "handling": grade_handling(state["action"], want) if want else ""})
    return {"id": case["conv_id"], "route": case.get("route", ""), "steps": steps}


def report_without_answer(rows: list[dict], name: str) -> None:
    """유형과 처리 결과를 저장하고 출력한다."""
    Path("outputs").mkdir(exist_ok=True)
    Path(f"outputs/dialogs-{name}-route.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    steps = [s for r in rows for s in r["steps"]]
    known = [r for r in rows if r["route"]]
    print(f"답변 없이 {len(rows)}개 대화, {len(steps)}차례 (분류 실패 {sum('호출 실패' in s['reason'] for s in steps)}건)")
    if known:
        print(f"첫 문의의 유형 {sum(r['steps'][0]['route'] == r['route'] for r in known)}/{len(known)}")
    if any(s["handling"] for s in steps):
        print("처리 " + ", ".join(f"{k} {sum(s['handling'] == k for s in steps)}" for k in ("맞음", "틀림", "보류")))
    for r in rows:
        for n, s in enumerate(r["steps"], 1):
            wrong_route = n == 1 and r["route"] and s["route"] != r["route"]
            if wrong_route or s["handling"] == "틀림" or not s["want"]:
                print(f"{r['id']} {n} {s['customer']}\n  -> {s['route']}/{s['action']} {s['confidence']:.2f}"
                      + (f"  정답 유형 {r['route']}" if wrong_route else "") + (f"  처리 {s['want']} 기대" if s["handling"] == "틀림" else ""))


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--final", action="store_true", help="평가용을 채점한다. 한 번만 연다")
    parser.add_argument("--set", choices=["golden", "new", "action", "cost", "fee"], default="golden")
    parser.add_argument("--only", default="", help="조정용 중 일부만. 예: C-001,C-005")
    parser.add_argument("--no-answer", action="store_true", help="답변 모델을 부르지 않고 유형과 처리만 본다")
    args = parser.parse_args()
    if args.set != "golden" and not args.final:
        raise SystemExit("새 대화는 코드를 고정한 뒤 한 번만 엽니다. 정말 마지막이면 --final을 붙여 주세요.")
    name = "final" if args.final else "dev"
    split = json.loads(Path("eval/dialog_split.json").read_text(encoding="utf-8"))
    ids = [i for i in split[name] if i not in split["excluded"]]
    if args.only and not args.final:
        ids = [i for i in ids if i in args.only.split(",")]
    golden = json.loads(Path("data/answer_goldenset_multiturn.json").read_text(encoding="utf-8-sig"))
    talks = [c for c in golden["conversations"] if c["conv_id"] in ids]
    if args.set == "new":
        name = "new"
        talks = json.loads(Path("eval/dialog_cases.json").read_text(encoding="utf-8"))["conversations"]

    if args.set in ("action", "cost", "fee"):
        name = args.set
        cases = json.loads(Path(f"eval/{name}_cases.json").read_text(encoding="utf-8"))["conversations"]
        talks = [{"conv_id": c["conv_id"], "title": "", "pattern": "", "turns": [
            t for text in c["turns"] for t in ({"role": "customer", "text": text}, {"role": "agent", "expect": {}})]} for c in cases]

    data = load_admin()
    examples = pick_examples("similar", load_labeled(), load_hard())
    classify = make_classifier("decision", examples, detail=True, clarify=True, intent=True)
    if args.no_answer:
        def only_route(case: dict) -> dict:
            said = " ".join(t["text"] for t in case["turns"] if t["role"] == "customer")
            return run_without_answer(case, classify, Admin(data, re.findall(r"O-\d{4}", said)))

        with ThreadPoolExecutor(8) as pool:
            report_without_answer(list(pool.map(only_route, talks)), name)
        return
    manual = Path("data/policy_modumall.md").read_text(encoding="utf-8-sig")
    agent = build_agent(classify, make_lookup_answer(make_client(), manual))

    def run(case: dict) -> dict:
        said = " ".join(t["text"] for t in case["turns"] if t["role"] == "customer")
        allowed = re.findall(r"O-\d{4}", said)
        talk, steps = Conversation(agent, Admin(data, allowed)), []
        for customer, agent_turn in zip(case["turns"][::2], case["turns"][1::2]):
            state = talk.say(customer["text"])
            seen = [x["result"]["order_id"] for x in state.get("lookups", []) if "order_id" in x["result"]]
            steps.append({
                "customer": customer["text"], "message": state["message"], "reference": agent_turn["expect"].get("reference", ""),
                "want": agent_turn["expect"].get("action", ""), "action": state["action"], "route": state["route"],
                "asked": bool(state.get("needs_lookup")), "reason": state["reason"],
                "lookups": [{"name": x["name"], "args": x["args"], "ok": "error" not in x["result"]} for x in state.get("lookups", [])],
                "ungrounded": state.get("ungrounded", []), "handed": bool(state.get("needs_action")), "rewritten": bool(state.get("rewritten")), "cost_added": state.get("cost_added", 0), "leaked": [o for o in seen if o not in allowed],
                "problems": grade(state, agent_turn["expect"]),
            })
        return {"id": case["conv_id"], "title": case["title"], "pattern": case["pattern"], "ok": not any(s["problems"] for s in steps), "steps": steps}

    with ThreadPoolExecutor(8) as pool:
        rows = list(pool.map(run, talks))
    Path("outputs").mkdir(exist_ok=True)
    Path(f"outputs/dialogs-{name}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    steps = [s for r in rows for s in r["steps"]]
    failed = sum("호출 실패" in s["reason"] for s in steps)
    if args.set in ("action", "cost", "fee"):
        print(f"대화 {len(rows)}개, {len(steps)}차례를 저장함 (채점하지 않음)")
    else:
        print(f"대화 {sum(r['ok'] for r in rows)}/{len(rows)}  차례 {sum(not s['problems'] for s in steps)}/{len(steps)}"
              + (f"  기준 {GOAL}" if args.final else ""))
    print(f"근거 없는 숫자로 막은 답 {sum(bool(s['ungrounded']) for s in steps)}건, 허용하지 않은 주문 조회 {sum(bool(s['leaked']) for s in steps)}건, 분류 실패 {failed}건")
    print(f"다시 쓴 답 {sum(s['rewritten'] for s in steps)}건, 처리 요청으로 넘긴 답 {sum(s['handed'] for s in steps)}건")
    for r in rows:
        for s in r["steps"]:
            if s["problems"]:
                print(f"\n{r['id']} {s['customer']}\n  -> [{s['route']}/{s['action']}] {s['message']}\n  조회 {s['lookups']}\n  {s['problems']} {s['ungrounded'] or ''}")


if __name__ == "__main__":
    main()
