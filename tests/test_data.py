"""데이터 불러오기와 분할을 시험한다.

하는 일
1. 작은 임시 파일로 정상 입력과 잘못된 입력을 확인한다.
2. data/가 있으면 실제 분할의 건수와 겹침도 확인하고, 없으면 건너뛴다.

근거: docs/00-mvp-plan.md 4절

이력
2026-12-22  eple  처음 작성 — 데이터 테스트
"""

import re
from pathlib import Path

import pandas as pd
import pytest

from cs_router.data import ROUTES, load_blind, load_hard, load_labeled

DATA = Path(__file__).resolve().parent.parent / "data"
HAS_LABELED = all((DATA / f).exists() for f in ["customer_inquiries.csv", "routing_answers.csv"])


def write(path, rows):
    pd.DataFrame(rows).to_csv(path, index=False, encoding="utf-8-sig")


def make_labeled(folder, mutate=None):
    # 앞 40건 중 4의 배수는 fewshot, 유형은 돌아가며 배정
    inq = [
        {"qa_id": str(i), "question": f"문의 {i}번", "category": "x", "intent_full": "y"}
        for i in range(40)
    ]
    ans = [
        {"qa_id": str(i), "route": ROUTES[i % 5], "split": "fewshot" if i % 4 == 0 else "eval"}
        for i in range(40)
    ]
    if mutate:
        mutate(inq, ans)
    write(folder / "customer_inquiries.csv", inq)
    write(folder / "routing_answers.csv", ans)
    return folder


def test_labeled_columns_and_split(tmp_path):
    df = load_labeled(make_labeled(tmp_path))
    assert list(df.columns) == ["qa_id", "question", "route", "split"]
    assert df["split"].value_counts().to_dict() == {"fewshot": 10, "dev": 15, "holdout": 15}
    head = df.iloc[:20]
    assert set(head.loc[head["split"] != "fewshot", "split"]) == {"dev"}
    table = pd.crosstab(df["route"], df["split"])
    assert (table["dev"] - table["holdout"]).abs().max() <= 1


def test_labeled_deterministic(tmp_path):
    make_labeled(tmp_path)
    pd.testing.assert_frame_equal(load_labeled(tmp_path), load_labeled(tmp_path))


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda q, a: q[1].update(question="   "), "빈 question"),
        (lambda q, a: q[1].update(qa_id="0"), "중복"),
        (lambda q, a: q[1].update(qa_id=""), "빈 qa_id"),
        (lambda q, a: a[1].update(route="ESCALATE"), "route"),
        (lambda q, a: a.pop(), "서로 다릅니다"),
        (lambda q, a: [r.pop("question") for r in q], "필요한 열"),
        (lambda q, a: q[1].update(question="문의, 0번!"), "같은 문의"),  # fewshot 과 dev
    ],
)
def test_labeled_bad_input(tmp_path, mutate, message):
    make_labeled(tmp_path, mutate)
    with pytest.raises(ValueError, match=message) as err:
        load_labeled(tmp_path)
    assert str(tmp_path) not in str(err.value)


def test_missing_and_empty_file(tmp_path):
    with pytest.raises(ValueError, match="파일이 없습니다") as err:
        load_blind(tmp_path / "test.csv")
    assert str(tmp_path) not in str(err.value)
    (tmp_path / "test.csv").write_bytes(b"")
    with pytest.raises(ValueError, match="읽지 못했습니다"):
        load_blind(tmp_path / "test.csv")


def hard_row(**kw):
    row = {"qa_id": "1", "question": "이거요", "route_expected": "OTHER", "route_alt": "",
           "hard_type": "극단단답", "note": "n"}
    return {**row, **kw}


def test_load_hard(tmp_path):
    write(tmp_path / "hard_cases.csv", [hard_row(), hard_row(qa_id="2", route_alt="SHIPPING")])
    df = load_hard(tmp_path)
    assert list(df.columns) == ["qa_id", "question", "route", "route_alt", "hard_type"]
    assert df["route_alt"].tolist() == ["", "SHIPPING"]


@pytest.mark.parametrize("kw", [{"route_expected": ""}, {"route_alt": "ETC"}, {"question": ""}])
def test_load_hard_bad(tmp_path, kw):
    write(tmp_path / "hard_cases.csv", [hard_row(**kw)])
    with pytest.raises(ValueError):
        load_hard(tmp_path)


def test_load_blind(tmp_path):
    path = tmp_path / "test.csv"
    write(path, [{"id": "007", "question": "NA"}, {"id": "008", "question": '따옴표 " , 줄\n바꿈'}])
    df = load_blind(path)
    assert list(df.columns) == ["id", "question"]
    assert df["id"].tolist() == ["007", "008"]
    assert df["question"][0] == "NA"


@pytest.mark.parametrize(
    "rows",
    [
        [{"id": "1", "question": ""}],
        [{"id": "1", "question": "a"}, {"id": "1", "question": "b"}],
        [{"id": "1", "text": "a"}],
    ],
)
def test_load_blind_bad(tmp_path, rows):
    write(tmp_path / "test.csv", rows)
    with pytest.raises(ValueError):
        load_blind(tmp_path / "test.csv")


# 아래는 실제 데이터가 있을 때만 (문의 문장은 출력하지 않는다)
@pytest.mark.skipif(not HAS_LABELED, reason="data/ 없음")
def test_real_split():
    df = load_labeled(DATA)
    assert df["split"].value_counts().to_dict() == {"holdout": 77, "dev": 76, "fewshot": 40}
    table = pd.crosstab(df["route"], df["split"])
    assert (table["dev"] - table["holdout"]).abs().max() <= 1

    head = df.iloc[:20]
    head = head[head["split"] != "fewshot"]
    assert len(head) == 15
    assert set(head["split"]) == {"dev"}

    norm = df["question"].map(lambda s: re.sub(r"[\W_]+", "", s).lower())
    overlap = int((df.groupby(norm)["split"].nunique() > 1).sum())
    assert overlap == 0

    same = df[["qa_id", "split"]].equals(load_labeled(DATA)[["qa_id", "split"]])
    assert same


@pytest.mark.skipif(not (DATA / "hard_cases.csv").exists(), reason="data/ 없음")
def test_real_hard():
    assert len(load_hard(DATA)) == 72


@pytest.mark.skipif(not (DATA / "test.csv").exists(), reason="data/ 없음")
def test_real_blind():
    rows = len(load_blind(DATA / "test.csv"))
    assert rows == 200
