"""대화 채점 결과를 정답 예시와 나란히 놓은 엑셀 파일을 만든다.

하는 일
1. uv run python scripts/export_dialogs.py로 실행한다. 결과는 outputs/dialogs.xlsx에 저장한다.
2. scripts/evaluate_dialogs.py가 남긴 결과를 읽기만 한다. 모델을 부르지 않아 비용이 들지 않는다.
3. 이미 만든 엑셀이 있으면 덮어쓰지 않는다. --out으로 다른 이름을 준다.

근거: docs/02-admin-lookup-plan.md 5절

이력
2026-12-22  eple  처음 작성 — 대화 비교 엑셀
"""

import argparse
import json
import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from export_review import ACTION_KO, safe

WANT_KO = {"ASK": "되묻기", "ANSWER": "답변", "CONFIRM": "동의 묻기", "OUT_OF_SCOPE": "범위 밖 안내", "ESCALATE": "상담원 이관"}
COLUMNS = [("묶음", 10), ("대화", 9), ("주제", 34), ("차례", 7), ("고객의 말", 40), ("에이전트 답변", 62), ("정답 예시", 62),
           ("정답 처리", 14), ("에이전트 처리", 16), ("조회한 것", 34), ("채점", 9), ("틀린 이유", 44), ("eple 확인", 12), ("메모", 30)]


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="outputs/dialogs.xlsx")
    path = Path(parser.parse_args().out)
    if path.exists():
        raise SystemExit(f"{path.name}이 이미 있습니다. 확인 내용이 지워지지 않게 --out으로 다른 이름을 주세요.")

    book = Workbook()
    sheet = book.active
    sheet.title = "대화"
    sheet.append([title for title, _ in COLUMNS])
    for name, title in (("new", "새 평가용"), ("final", "평가용(공개됨)"), ("dev", "조정용")):
        source = Path(f"outputs/dialogs-{name}.json")
        if not source.exists():
            raise SystemExit(f"{source.name}이 없습니다. 먼저 scripts/evaluate_dialogs.py를 실행해 주세요.")
        for talk in json.loads(source.read_text(encoding="utf-8")):
            for n, s in enumerate(talk["steps"], 1):
                looked = "\n".join(f"{x['name']} ({'성공' if x['ok'] else '실패'})" for x in s["lookups"])
                done = "답변 + 되물음" if s["action"] == "HANDLE" and s["asked"] else ACTION_KO[s["action"]]
                sheet.append([title, talk["id"], safe(talk["title"]), n, safe(s["customer"]), safe(s["message"]), safe(s["reference"]),
                              WANT_KO[s["want"]], done, looked, "다름" if s["problems"] else "맞음", safe("\n".join(s["problems"]))])
    last = sheet.max_row
    head, yellow = PatternFill("solid", fgColor="1F3864"), PatternFill("solid", fgColor="FFF2CC")
    for row in sheet.iter_rows(min_row=1, max_row=last, max_col=len(COLUMNS)):
        for cell in row:
            first = cell.row == 1
            cell.font = Font(name="맑은 고딕", size=10, bold=first, color="FFFFFF" if first else "000000")
            cell.alignment = Alignment(vertical="center" if first else "top", wrap_text=True)
            if first:
                cell.fill = head
            elif cell.column >= 13:
                cell.fill = yellow
    for n, (_, width) in enumerate(COLUMNS, 1):
        sheet.column_dimensions[get_column_letter(n)].width = width
    sheet.freeze_panes = "F2"
    sheet.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNS))}{last}"
    sheet.conditional_formatting.add(f"K2:K{last}", FormulaRule(formula=['K2="다름"'], fill=PatternFill("solid", bgColor="F8CBAD")))
    choice = DataValidation(type="list", formula1='"좋음,이상함,애매함"', allow_blank=True)
    sheet.add_data_validation(choice)
    choice.add(f"M2:M{last}")
    book.save(path)
    print(f"저장: {path} ({last - 1}차례)")


if __name__ == "__main__":
    main()
