"""정답 문의, 어려운 문의, 블라인드 문의를 읽고 평가용으로 나눈다.

하는 일
1. 열, id 중복, 빈 문의, 허용하지 않은 유형을 검사한다.
2. 정답 문의를 fewshot 40, dev 76, holdout 77로 나눈다. 여러 번 불러도 결과가 같다.
3. 이미 사람이 본 앞 20행은 holdout에 넣지 않는다.
4. 정답을 암시하는 열(category, intent_full)은 돌려주지 않는다.

근거: docs/00-mvp-plan.md 4절, 6절

이력
2026-12-22  eple  처음 작성 — 데이터 불러오기와 분할
"""

import random
import re
from pathlib import Path

import pandas as pd

ROUTES = ["ORDER_PLACE", "PRODUCT_INFO", "SHIPPING", "RETURN_REFUND", "OTHER"]
SEED = 42
SEEN_HEAD = 20  # 분할 전에 사람이 본 원본 앞부분 행 수


def _read_csv(path: Path, required: list[str], id_col: str) -> pd.DataFrame:
    # 오류 메시지에는 파일 이름만 쓴다(절대 경로 노출 금지)
    name = path.name
    try:
        df = pd.read_csv(path, encoding="utf-8-sig", dtype=str, keep_default_na=False)
    except FileNotFoundError:
        raise ValueError(f"{name}: 파일이 없습니다.") from None
    except (OSError, ValueError):
        raise ValueError(f"{name}: CSV 파일을 읽지 못했습니다.") from None
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"{name}: 필요한 열이 없습니다: {', '.join(missing)}")
    if df.empty:
        raise ValueError(f"{name}: 데이터 행이 없습니다.")
    if (df[id_col].str.strip() == "").any():
        raise ValueError(f"{name}: 빈 {id_col} 값이 있습니다.")
    dup = df.loc[df[id_col].duplicated(), id_col]
    if not dup.empty:
        raise ValueError(f"{name}: {id_col} 가 중복됩니다: {', '.join(dup.head(5))}")
    return df


def _check_questions(df: pd.DataFrame, name: str, id_col: str) -> None:
    bad = df.loc[df["question"].str.strip() == "", id_col]
    if not bad.empty:
        raise ValueError(f"{name}: 빈 question 이 있습니다. {id_col}: {', '.join(bad.head(5))}")


def _check_routes(df: pd.DataFrame, col: str, name: str, id_col: str, allow_empty: bool = False) -> None:
    allowed = ROUTES + [""] if allow_empty else ROUTES
    bad = df.loc[~df[col].isin(allowed), id_col]
    if not bad.empty:
        # 값 자체는 싣지 않는다(열이 밀리면 문의 문장이 노출될 수 있음)
        raise ValueError(f"{name}: 허용하지 않는 {col} 값이 있습니다. {id_col}: {', '.join(bad.head(5))}")


def _normalize(text: str) -> str:
    return re.sub(r"[\W_]+", "", text).lower()


def load_labeled(data_dir: str | Path = "data") -> pd.DataFrame:
    """정답 문의. 열: qa_id, question, route, split(fewshot/dev/holdout)."""
    data_dir = Path(data_dir)
    inq = _read_csv(data_dir / "customer_inquiries.csv", ["qa_id", "question"], "qa_id")
    ans = _read_csv(data_dir / "routing_answers.csv", ["qa_id", "route", "split"], "qa_id")
    _check_questions(inq, "customer_inquiries.csv", "qa_id")
    _check_routes(ans, "route", "routing_answers.csv", "qa_id")
    if set(inq["qa_id"]) != set(ans["qa_id"]):
        raise ValueError("customer_inquiries.csv 와 routing_answers.csv 의 qa_id 가 서로 다릅니다.")

    # 원본 파일 순서를 유지하고, 정답을 암시하는 열은 여기서 버린다
    df = inq[["qa_id", "question"]].merge(ans[["qa_id", "route", "split"]], on="qa_id", how="left")

    is_fewshot = df["split"] == "fewshot"
    head = df.index < SEEN_HEAD
    forced = set(df.loc[head & ~is_fewshot, "qa_id"])
    rest = df.loc[~is_fewshot]

    # 유형별 dev 몫: 절반씩, 홀수 유형의 남는 건은 dev 총합이 전체의 절반(내림)이 되게 배분
    counts = {r: int((rest["route"] == r).sum()) for r in ROUTES}
    quota = {r: n // 2 for r, n in counts.items()}
    extra = len(rest) // 2 - sum(quota.values())
    for r in [r for r in ROUTES if counts[r] % 2][:extra]:
        quota[r] += 1

    rng = random.Random(SEED)
    dev = set(forced)
    for r in ROUTES:
        ids = rest.loc[rest["route"] == r, "qa_id"]
        pool = sorted(i for i in ids if i not in forced)
        need = quota[r] - (len(ids) - len(pool))
        if need < 0:
            raise ValueError(f"{r}: 먼저 본 문의가 dev 몫보다 많아 균형 있게 나눌 수 없습니다.")
        dev.update(rng.sample(pool, need))

    df["split"] = [
        "fewshot" if few else "dev" if qa_id in dev else "holdout"
        for qa_id, few in zip(df["qa_id"], is_fewshot)
    ]
    # 같은 문장이 두 묶음에 걸치면 평가가 오염된다
    if (df.groupby(df["question"].map(_normalize))["split"].nunique() > 1).any():
        raise ValueError("서로 다른 분할에 같은 문의 문장이 있습니다.")
    return df[["qa_id", "question", "route", "split"]].reset_index(drop=True)


def load_hard(data_dir: str | Path = "data") -> pd.DataFrame:
    """어려운 문의. 열: qa_id, question, route, route_alt, hard_type."""
    name = "hard_cases.csv"
    df = _read_csv(
        Path(data_dir) / name,
        ["qa_id", "question", "route_expected", "route_alt", "hard_type"],
        "qa_id",
    )
    _check_questions(df, name, "qa_id")
    _check_routes(df, "route_expected", name, "qa_id")
    _check_routes(df, "route_alt", name, "qa_id", allow_empty=True)
    df = df.rename(columns={"route_expected": "route"})
    return df[["qa_id", "question", "route", "route_alt", "hard_type"]]


def load_blind(path: str | Path = "data/test.csv") -> pd.DataFrame:
    """블라인드 문의. 열: id, question."""
    path = Path(path)
    df = _read_csv(path, ["id", "question"], "id")
    _check_questions(df, path.name, "id")
    return df[["id", "question"]]
