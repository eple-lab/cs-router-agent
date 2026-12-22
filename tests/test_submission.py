"""예측 파일 검사와 저장을 시험한다.

하는 일
1. 정상 입력과 잘못된 입력을 작은 DataFrame으로 확인한다.
2. 문제가 있으면 파일이 만들어지지 않는지 본다.

근거: docs/00-mvp-plan.md 4절 "블라인드 예측 파일"

이력
2026-12-22  eple  처음 작성 — 예측 파일 테스트
"""

import pandas as pd
import pytest

from cs_router.submission import validate_submission, write_submission

BLIND = pd.DataFrame({"id": ["b", "a", "c"], "question": ["q1", "q2", "q3"]})


def pred(ids=("a", "b", "c"), routes=("OTHER", "SHIPPING", "ORDER_PLACE")):
    return pd.DataFrame({"id": list(ids), "route": list(routes)})


def test_ok_and_written_in_blind_order(tmp_path):
    assert validate_submission(pred(), BLIND) == []
    path = tmp_path / "out" / "s.csv"
    write_submission(pred(), BLIND, path)
    assert path.read_bytes() == b"id,route\nb,SHIPPING\na,OTHER\nc,ORDER_PLACE\n"


def test_numeric_ids_match_string_ids():
    blind = pd.DataFrame({"id": ["1", "2"]})
    assert validate_submission(pred([1, 2], ["OTHER", "OTHER"]), blind) == []


@pytest.mark.parametrize(
    "frame, message",
    [
        (pred().rename(columns={"route": "label"}), "열은"),
        (pred()[["route", "id"]], "열은"),
        (pred().assign(extra=1), "열은"),
        (pred().iloc[:2], "누락"),
        (pred(("a", "b", "z")), "입력에 없는"),
        (pred(("a", "a", "c")), "중복"),
        (pred(("a", "b", None)), "빈 id"),
        (pred(routes=("OTHER", "", "OTHER")), "빈 route"),
        (pred(routes=("OTHER", None, "OTHER")), "빈 route"),
        (pred(routes=("OTHER", "ESCALATE", "OTHER")), "허용하지 않는"),
        (pred(routes=("OTHER", "other", "OTHER")), "허용하지 않는"),
        (pred().iloc[:0], "행 수"),
    ],
)
def test_problems_block_writing(tmp_path, frame, message):
    assert any(message in p for p in validate_submission(frame, BLIND))
    path = tmp_path / "s.csv"
    with pytest.raises(ValueError, match="검사 실패"):
        write_submission(frame, BLIND, path)
    assert not path.exists()
