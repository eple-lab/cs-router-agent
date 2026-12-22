"""용건 나누기를 처음 보는 문의 40건으로 채점한다.

하는 일
1. uv run python scripts/evaluate_intent.py --final로 실행한다. 조정이 끝난 뒤 한 번만 연다.
2. 같은 문의를 지금 라우터와 용건 나누기를 붙인 라우터로 분류해 비교한다. 답변은 만들지 않는다.
3. 채점 전에 정한 기준과 비교하고 결과를 outputs/에 저장한다. 실패한 문의가 있으면 채점하지 않는다.

근거: docs/10-intent-split-plan.md 3절

이력
2026-12-22  eple  처음 작성 — 용건 나누기 채점
"""

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

from cs_router.data import load_hard, load_labeled
from cs_router.evaluation import classify_many
from cs_router.factory import make_classifier, pick_examples

GOAL_TWO = 17


def judge(two_before: int, two_after: int, one_before: int, one_after: int) -> dict[str, bool]:
    """채점 전에 정한 기준을 본다."""
    return {
        f"두 개 {GOAL_TWO}건 이상": two_after >= GOAL_TWO,
        "두 개가 지금보다 많음": two_after > two_before or two_before >= 19 and two_after >= two_before,
        "하나가 줄지 않음": one_after >= one_before,
    }


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--final", action="store_true")
    if not parser.parse_args().final:
        raise SystemExit("새 문의는 조정이 끝난 뒤 한 번만 엽니다. 정말 마지막이면 --final을 붙여 주세요.")
    cases = pd.DataFrame(json.loads(Path("eval/intent_cases.json").read_text(encoding="utf-8"))["cases"])
    examples = pick_examples("similar", load_labeled(), load_hard())
    for name, intent in (("before", False), ("after", True)):
        got = classify_many(make_classifier("decision", examples, detail=True, clarify=True, intent=intent), cases["question"])
        cases[[name, f"{name}_confidence", f"{name}_reason", f"{name}_error"]] = got[["pred", "confidence", "reason", "error"]]
    Path("outputs").mkdir(exist_ok=True)
    cases.to_csv("outputs/intent-final.csv", index=False, encoding="utf-8-sig")

    failed = int((cases["before_error"] != "").sum() + (cases["after_error"] != "").sum())
    if failed:
        raise SystemExit(f"분류에 실패한 문의가 {failed}건 있어 채점하지 않습니다.")
    right = {(kind, name): int((group[name] == group["route"]).sum())
             for kind, group in cases.groupby("kind") for name in ("before", "after")}
    for kind, label in (("two", "용건 두 개"), ("single", "용건 하나")):
        print(f"{label}: 지금 {right[kind, 'before']}, 용건 나누기 {right[kind, 'after']} / {(cases['kind'] == kind).sum()}")
    for text, ok in judge(right["two", "before"], right["two", "after"], right["single", "before"], right["single", "after"]).items():
        print(f"  {text}: {'통과' if ok else '미달'}")
    print("\n틀리거나 바뀐 문의")
    for row in cases[(cases["after"] != cases["route"]) | (cases["before"] != cases["after"])].itertuples():
        print(f"  {row.id} {row.kind} {row.note} 정답 {row.route} | 지금 {row.before} | 나누기 {row.after} | {row.question}\n      {row.after_reason}")


if __name__ == "__main__":
    main()
