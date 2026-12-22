"""조정용, 어려운 문의, holdout에서 라우터를 채점한다.

하는 일
1. uv run python scripts/evaluate.py --router rule --split dev로 실행한다.
2. 점수, 혼동 행렬, 확신도 표를 보여 주고 결과를 outputs/에 저장한다.
3. holdout은 --final을 붙여야 열리고, 틀린 문의의 원문은 보여 주지 않는다.

근거: docs/00-mvp-plan.md 4절

이력
2026-12-22  eple  처음 작성 — 라우터 채점
2026-12-22  eple  용건 나누기(--intent) 추가
"""

import argparse
import sys
import time
from pathlib import Path

from cs_router.data import load_hard, load_labeled
from cs_router.evaluation import classify_many, matrix, score, threshold_table
from cs_router.factory import ROUTER_NAMES, make_classifier, pick_examples


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--router", choices=ROUTER_NAMES, required=True)
    parser.add_argument("--split", choices=["dev", "hard", "holdout"], default="dev")
    parser.add_argument("--examples", choices=["none", "fewshot", "similar"], default="none")
    parser.add_argument("--detail", action="store_true", help="세부 기준을 넣는다")
    parser.add_argument("--clarify", action="store_true", help="되묻기 판단도 함께 받는다 (decision, llm)")
    parser.add_argument("--before", action="store_true", help="매뉴얼에 맞춰 바꾸기 전의 세부 기준을 쓴다")
    parser.add_argument("--intent", action="store_true", help="용건이 두 개면 첫 용건으로 분류한다 (--clarify와 함께)")
    parser.add_argument("--final", action="store_true", help="라우터를 모두 정한 뒤 holdout을 연다")
    parser.add_argument("--workers", type=int, default=8, help="동시에 분류할 문의 수")
    args = parser.parse_args()
    if args.split == "holdout" and not args.final:
        raise SystemExit("holdout은 라우터를 모두 정한 뒤 한 번만 엽니다. 정말 마지막이면 --final을 붙여 주세요.")

    labeled = load_labeled()
    hard = load_hard()
    examples = pick_examples(args.examples, labeled, hard)
    data = hard if args.split == "hard" else labeled[labeled["split"] == args.split]
    data = data.reset_index(drop=True)

    started = time.perf_counter()
    result = data.join(classify_many(make_classifier(args.router, examples, args.detail, args.clarify, args.intent, args.before), data["question"], workers=args.workers))
    seconds = time.perf_counter() - started
    name = f"{args.router}-{args.examples}{'-detail' if args.detail else ''}{'-clarify' if args.clarify else ''}{'-intent' if args.intent else ''}{'-before' if args.before else ''}-{args.split}"
    Path("outputs").mkdir(exist_ok=True)
    result.to_csv(f"outputs/{name}.csv", index=False, encoding="utf-8-sig")  # 엑셀에서 한글이 깨지지 않게

    s = score(result)
    print(f"[{name}] {s['n']}건  정확도 {s['accuracy']:.3f}  macro F1 {s['macro_f1']:.3f}  {seconds:.1f}초\n")
    print(matrix(result).to_string(), "\n")
    print(threshold_table(result).round(3).to_string(index=False))
    if args.split != "holdout":
        miss = result[result["pred"] != result["route"]]
        print(f"\n틀린 문의 {len(miss)}건")
        for row in miss.itertuples():
            print(f"  정답 {row.route:13s} 예측 {row.pred:13s} {row.confidence:.2f}  {row.question}")


if __name__ == "__main__":
    main()
