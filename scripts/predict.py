"""정답이 없는 200건을 분류해 id,route CSV로 저장한다.

하는 일
1. uv run python scripts/predict.py --router llm --examples similar --detail로 실행한다.
2. 형식 검사를 통과하면 outputs/에 저장한다.
3. 실패한 문의가 하나라도 있으면 파일을 만들지 않는다.

근거: docs/00-mvp-plan.md 4절 "블라인드 예측 파일" · docs/decisions/0003-router-choice.md

이력
2026-12-22  eple  처음 작성 — 블라인드 예측 파일 만들기
"""

import argparse
import sys

import pandas as pd

from cs_router.data import load_blind, load_hard, load_labeled
from cs_router.evaluation import classify_many
from cs_router.factory import ROUTER_NAMES, make_classifier, pick_examples
from cs_router.submission import write_submission


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--router", choices=ROUTER_NAMES, required=True)
    parser.add_argument("--examples", choices=["none", "fewshot", "similar"], default="none")
    parser.add_argument("--detail", action="store_true", help="세부 기준을 넣는다")
    parser.add_argument("--use-holdout", action="store_true", help="holdout 채점 뒤에만: 정답 문의를 모두 예시 후보로 쓴다")
    parser.add_argument("--workers", type=int, default=8, help="동시에 분류할 문의 수")
    args = parser.parse_args()

    examples = pick_examples(args.examples, load_labeled(), load_hard(), args.use_holdout)
    blind = load_blind()
    result = classify_many(make_classifier(args.router, examples, args.detail), blind["question"], workers=args.workers)
    failed = blind.loc[result["pred"].isna().to_numpy(), "id"].tolist()
    if failed:
        raise SystemExit(f"분류에 실패한 문의가 {len(failed)}건 있어 파일을 만들지 않았습니다: {', '.join(map(str, failed[:10]))}")
    name = f"{args.router}-{args.examples}{'-detail' if args.detail else ''}{'-all' if args.use_holdout else ''}"
    path = f"outputs/submission-{name}.csv"
    pred = pd.DataFrame({"id": blind["id"].to_numpy(), "route": result["pred"]})
    write_submission(pred, blind, path)
    print(f"저장: {path} ({len(pred)}건)")
    print(pred["route"].value_counts().to_string())


if __name__ == "__main__":
    main()
