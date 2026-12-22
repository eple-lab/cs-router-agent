"""에이전트의 답변과 정답을 나란히 놓은 엑셀 파일을 만든다.

하는 일
1. uv run python scripts/export_review.py로 실행한다. 결과는 outputs/review.xlsx에 저장한다.
2. 정답이 있는 문의를 에이전트로 처리해 유형, 처리, 답변을 받는다. 받은 답은 outputs/review.json에 남긴다.
3. 이미 받은 답은 다시 부르지 않는다. 새로 받으려면 --refresh를 붙인다. 모델 비용이 든다.
4. 답변 문장의 정답은 데이터에 없다. 유형과 처리만 정답과 비교하고, 문장은 사람이 확인하게 칸을 둔다.
5. 이미 만든 엑셀이 있으면 덮어쓰지 않는다. 사람이 적은 확인 내용이 지워지기 때문이다. --out으로 다른 이름을 준다.

근거: docs/01-clarify-plan.md 6절

이력
2026-12-22  eple  처음 작성 — 답변·정답 비교 엑셀
"""

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from cs_router.answer import make_answer
from cs_router.conversation import Conversation
from cs_router.data import load_hard, load_labeled
from cs_router.factory import make_classifier, make_client, pick_examples
from cs_router.graph import build_agent

CACHE = Path("outputs/review.json")
ROUTE_KO = {"ORDER_PLACE": "주문·구매", "PRODUCT_INFO": "상품 문의", "SHIPPING": "배송",
            "RETURN_REFUND": "교환·반품·환불", "OTHER": "그 외(범위 밖·모호)"}
ACTION_KO = {"HANDLE": "답변", "CLARIFY": "되묻기", "ESCALATE": "상담원 이관", "OUT_OF_SCOPE": "범위 밖 안내"}
SPLIT_KO = {"fewshot": "예시용", "dev": "조정용", "holdout": "holdout"}
HARD_ACTION = {"극단단답": "CLARIFY", "문맥의존": "CLARIFY", "분류체계밖": "OUT_OF_SCOPE"}
KIND_ACTION = {"vague": "CLARIFY", "out_of_scope": "OUT_OF_SCOPE", "typo": "HANDLE"}
KIND_KO = {"vague": "모호", "out_of_scope": "범위 밖", "clear": "짧지만 분명", "typo": "오타"}
COLUMNS = [("번호", 10), ("묶음", 13), ("세부", 13), ("고객 문의", 44), ("정답 유형", 18), ("에이전트 유형", 18),
           ("유형 비교", 11), ("정답 처리", 14), ("에이전트 처리", 14), ("처리 비교", 11), ("에이전트 답변", 70),
           ("조회 필요", 10), ("확신도", 9), ("판단 근거", 40), ("참고: 기대 행동", 40), ("eple 확인", 12), ("메모", 30)]


def load_rows() -> list[dict]:
    """정답이 있는 문의를 한 목록으로 모은다."""
    rows = [{"id": r.qa_id, "group": SPLIT_KO[r.split], "kind": "", "question": r.question,
             "route": r.route, "action": "", "note": ""} for r in load_labeled().itertuples()]
    behavior = pd.read_csv("data/hard_cases.csv", encoding="utf-8-sig", dtype=str).set_index("qa_id")["expected_behavior"]
    rows += [{"id": r.qa_id, "group": "어려운 문의", "kind": r.hard_type, "question": r.question, "route": r.route,
              "action": HARD_ACTION.get(r.hard_type, ""), "note": behavior[r.qa_id]} for r in load_hard().itertuples()]
    for name, key, title in (("clarify", "singles", "되묻기 평가"), ("typo", "cases", "오타 평가")):
        for c in json.loads(Path(f"eval/{name}_cases.json").read_text(encoding="utf-8"))[key]:
            rows.append({"id": f"{name}-{c['id']}", "group": title, "kind": KIND_KO[c["kind"]], "question": c["question"],
                         "route": c.get("route") or ("OTHER" if c["kind"] != "clear" else ""),
                         "action": KIND_ACTION.get(c["kind"], ""), "note": ""})
    return rows


def run_agent(rows: list[dict], refresh: bool, workers: int) -> dict:
    """아직 답이 없는 문의만 처리한다. 100건마다 저장해 중간에 끊겨도 이어 간다."""
    done = {} if refresh or not CACHE.exists() else json.loads(CACHE.read_text(encoding="utf-8"))
    todo = [r for r in rows if r["id"] not in done]
    if not todo:
        return done
    client = make_client()
    examples = pick_examples("similar", load_labeled(), load_hard())
    manual = Path("data/policy_modumall.md").read_text(encoding="utf-8-sig")
    agent = build_agent(make_classifier("decision", examples, detail=True, clarify=True), make_answer(client, manual))
    CACHE.parent.mkdir(exist_ok=True)
    for i in range(0, len(todo), 100):
        batch = todo[i:i + 100]
        with ThreadPoolExecutor(workers) as pool:
            states = list(pool.map(lambda r: Conversation(agent).say(r["question"]), batch))
        for r, s in zip(batch, states):
            if "호출 실패" not in s["reason"]:
                done[r["id"]] = {k: s.get(k) for k in ("route", "action", "message", "confidence", "reason", "needs_lookup")}
        CACHE.write_text(json.dumps(done, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{min(i + 100, len(todo))}/{len(todo)}건 처리", flush=True)
    return done


def safe(text) -> str:
    """엑셀이 수식으로 읽지 않게 한다."""
    text = str(text or "")
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def build(rows: list[dict], done: dict, path: Path) -> None:
    font = Font(name="맑은 고딕", size=10)
    bold = Font(name="맑은 고딕", size=10, bold=True, color="FFFFFF")
    head = PatternFill("solid", fgColor="1F3864")
    book = Workbook()
    sheet = book.active
    sheet.title = "비교"
    for c, (title, width) in enumerate(COLUMNS, 1):
        cell = sheet.cell(1, c, title)
        cell.font, cell.fill = bold, head
        cell.alignment = Alignment(horizontal="center", vertical="center")
        sheet.column_dimensions[get_column_letter(c)].width = width
    for n, r in enumerate(rows, 2):
        a = done[r["id"]]
        lookup = "" if a["needs_lookup"] is None else "예" if a["needs_lookup"] else "아니요"
        values = [r["id"], r["group"], r["kind"], safe(r["question"]), ROUTE_KO.get(r["route"], ""), ROUTE_KO[a["route"]],
                  "" if not r["route"] else "맞음" if r["route"] == a["route"] else "다름",
                  ACTION_KO.get(r["action"], ""), ACTION_KO[a["action"]],
                  "" if not r["action"] else "맞음" if r["action"] == a["action"] else "다름",
                  safe(a["message"]), lookup, a["confidence"], safe(a["reason"]), safe(r["note"]), None, None]
        for c, value in enumerate(values, 1):
            cell = sheet.cell(n, c, value)
            cell.font = font
            cell.alignment = Alignment(vertical="top", wrap_text=True)
        sheet.cell(n, 13).number_format = "0.00"
    last = len(rows) + 1
    sheet.freeze_panes = "E2"
    sheet.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNS))}{last}"
    red = PatternFill("solid", bgColor="F8CBAD")
    for col in "GJ":
        sheet.conditional_formatting.add(f"{col}2:{col}{last}", FormulaRule(formula=[f'{col}2="다름"'], fill=red))
    yellow = PatternFill("solid", fgColor="FFF2CC")
    for n in range(2, last + 1):
        sheet.cell(n, 16).fill = sheet.cell(n, 17).fill = yellow
    choice = DataValidation(type="list", formula1='"좋음,이상함,애매함"', allow_blank=True)
    sheet.add_data_validation(choice)
    choice.add(f"P2:P{last}")

    info = book.create_sheet("요약과 설명")
    info.column_dimensions["A"].width = 22
    for col in "BCDEF":
        info.column_dimensions[col].width = 16
    lines = [["묶음", "문의 수", "유형 맞음", "유형 다름", "처리 맞음", "처리 다름"]]
    groups = list(dict.fromkeys(r["group"] for r in rows))
    for i, g in enumerate(groups, 2):
        count = lambda col, word: f"=COUNTIFS('비교'!$B$2:$B${last},$A{i},'비교'!${col}$2:${col}${last},\"{word}\")"
        lines.append([g, f"=COUNTIF('비교'!$B$2:$B${last},$A{i})", count("G", "맞음"), count("G", "다름"), count("J", "맞음"), count("J", "다름")])
    end = len(groups) + 1
    lines.append(["합계"] + [f"=SUM({c}2:{c}{end})" for c in "BCDEF"])
    lines += [[], ["읽는 방법"],
              ["비교 시트의 첫 줄에서 필터를 쓴다. 예: 유형 비교 = 다름, 에이전트 처리 = 답변"],
              ["정답 유형과 정답 처리는 데이터에 있거나 문의 종류에서 정한 값이다. 비어 있으면 정답이 정해지지 않은 것이다."],
              ["답변 문장의 정답은 데이터에 없다. 문장이 괜찮은지는 노란 칸(eple 확인, 메모)에 적는다."],
              ["예시용·조정용·어려운 문의는 만들 때 참고했으므로 실제보다 잘 맞는다. holdout과 평가 묶음이 실제 실력에 가깝다."],
              ["'조회 필요 = 예'는 상품·주문마다 다른 값이라 상품명이나 주문번호를 물은 답변이다."]]
    for n, line in enumerate(lines, 1):
        for c, value in enumerate(line, 1):
            cell = info.cell(n, c, value)
            cell.font = bold if n == 1 else font
            if n == 1:
                cell.fill = head
    book.save(path)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh", action="store_true", help="모든 답변을 새로 받는다 (비용 발생)")
    parser.add_argument("--workers", type=int, default=16)
    parser.add_argument("--out", default="outputs/review.xlsx")
    args = parser.parse_args()
    path = Path(args.out)
    if path.exists():
        raise SystemExit(f"{path.name}이 이미 있습니다. 확인 내용이 지워지지 않게 --out으로 다른 이름을 주세요.")
    rows = load_rows()
    done = run_agent(rows, args.refresh, args.workers)
    missing = [r["id"] for r in rows if r["id"] not in done]
    if missing:
        raise SystemExit(f"{len(missing)}건을 처리하지 못했습니다. 다시 실행하면 이 문의만 처리합니다.")
    build(rows, done, path)
    print(f"저장: {path} ({len(rows)}건)")


if __name__ == "__main__":
    main()
