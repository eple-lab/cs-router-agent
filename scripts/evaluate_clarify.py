"""되묻기를 처음 보는 평가 문의로 채점한다.

하는 일
1. uv run python scripts/evaluate_clarify.py --set typo --final로 실행한다. 기준값을 정한 뒤 한 번만 연다.
2. clarify 묶음은 모호한 문의, 분명한 문의, 범위 밖 문의, 두 번 주고받는 대화를, typo 묶음은 오타 문의와 모호한 문의를 채점한다.
3. 완료 기준과 비교하고, 틀린 문의와 확률을 보여 준다. 결과는 outputs/에 저장한다.
4. 답변은 만들지 않는다. 분류와 처리 판단만 본다.

근거: docs/01-clarify-plan.md 3절, 6절

이력
2026-12-22  eple  처음 작성 — 되묻기 채점
2026-12-22  eple  오타 문의 묶음(typo) 추가
"""

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from cs_router.conversation import Conversation
from cs_router.data import load_hard, load_labeled
from cs_router.factory import make_classifier, pick_examples
from cs_router.graph import build_agent

GOALS = {
    "clarify": {"vague": 18, "clear": 9, "out_of_scope": 9, "dialog": 8},
    "typo": {"typo": 17, "vague": 9},
}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--set", choices=list(GOALS), default="clarify")
    parser.add_argument("--final", action="store_true")
    args = parser.parse_args()
    if not args.final:
        raise SystemExit("평가 문의는 기준값을 정한 뒤 한 번만 엽니다. 정말 마지막이면 --final을 붙여 주세요.")
    cases = json.loads(Path(f"eval/{args.set}_cases.json").read_text(encoding="utf-8"))
    examples = pick_examples("similar", load_labeled(), load_hard())
    agent = build_agent(make_classifier("decision", examples, detail=True, clarify=True))

    def single(case: dict) -> dict:
        s = Conversation(agent).say(case["question"])
        ok = {"vague": s["action"] == "CLARIFY", "clear": s["action"] != "CLARIFY",
              "typo": s["action"] == "HANDLE" and s["route"] == case.get("route"),
              "out_of_scope": s["action"] == "OUT_OF_SCOPE"}[case["kind"]]
        return {**case, "ok": ok, "steps": [step(s)]}

    def dialog(case: dict) -> dict:
        talk = Conversation(agent)
        states = [talk.say(turn) for turn in case["turns"]]
        last = states[-1]
        want = case["expected"]
        reached = last["action"] == "ESCALATE" if want == "ESCALATE" else last["route"] == want and last["action"] in ("HANDLE", "OUT_OF_SCOPE")
        return {**case, "kind": "dialog", "ok": states[0]["action"] == "CLARIFY" and reached, "steps": [step(s) for s in states]}

    with ThreadPoolExecutor(8) as pool:
        rows = list(pool.map(single, cases.get("singles") or cases["cases"]))
        rows += list(pool.map(dialog, cases.get("dialogs", [])))
    Path("outputs").mkdir(exist_ok=True)
    Path(f"outputs/{args.set}-final.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    broken = sum("호출 실패" in s["reason"] for r in rows for s in r["steps"])
    if broken:
        raise SystemExit(f"호출에 실패한 차례가 {broken}번 있어 채점하지 않습니다.")
    for kind, goal in GOALS[args.set].items():
        group = [r for r in rows if r["kind"] == kind]
        right = sum(r["ok"] for r in group)
        print(f"{kind:13s} {right}/{len(group)}  기준 {goal}  {'통과' if right >= goal else '미달'}")
    twice = sum([s["action"] for s in r["steps"]].count("CLARIFY") > 1 for r in rows)
    print(f"연속 되묻기 {twice}건\n\n틀린 문의")
    for r in rows:
        if not r["ok"]:
            print(f"  {r['id']} {r['kind']} {r.get('question') or r['turns']} {r.get('expected') or r.get('route') or ''}")
            for s in r["steps"]:
                print(f"      {s['action']} {s['route']} 확신도 {s['confidence']:.2f} unclear {s['unclear']:.2f}")


def step(s: dict) -> dict:
    return {k: s.get(k) for k in ("action", "route", "confidence", "reason")} | {"unclear": s.get("unclear", 0.0)}


if __name__ == "__main__":
    main()
