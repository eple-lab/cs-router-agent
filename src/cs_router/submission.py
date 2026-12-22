"""예측 결과(id, route)를 검사하고 CSV로 저장한다.

하는 일
1. 열, 행 수, id 누락·초과·중복, 빈 값, 허용하지 않은 유형을 검사한다.
2. 문제가 하나라도 있으면 저장하지 않는다.
3. 입력 파일의 id 순서대로 쓴다.

근거: docs/00-mvp-plan.md 4절 "블라인드 예측 파일"

이력
2026-12-22  eple  처음 작성 — 예측 파일 검사와 저장
"""

from pathlib import Path

import pandas as pd

from cs_router.data import ROUTES

COLUMNS = ["id", "route"]


def _text(series: pd.Series) -> pd.Series:
    # 결측은 빈 문자열, 나머지는 문자열로 비교
    return series.astype(object).where(series.notna(), "").astype(str)


def _sample(ids) -> str:
    ids = list(ids)
    return ", ".join(ids[:5]) + (" 등" if len(ids) > 5 else "")


def validate_submission(pred_df: pd.DataFrame, blind_df: pd.DataFrame) -> list[str]:
    """문제 목록을 돌려준다. 빈 목록이면 통과."""
    if list(pred_df.columns) != COLUMNS:
        return ["열은 id,route 두 개여야 합니다(순서 포함)."]

    problems = []
    if len(pred_df) != len(blind_df):
        problems.append(f"행 수가 다릅니다: 예측 {len(pred_df)}건, 입력 {len(blind_df)}건")

    ids, routes = _text(pred_df["id"]), _text(pred_df["route"])
    blind_ids = _text(blind_df["id"])
    empty_id = ids.str.strip() == ""
    empty_route = routes.str.strip() == ""

    if empty_id.any():
        problems.append(f"빈 id 가 {int(empty_id.sum())}건 있습니다.")
    if empty_route.any():
        problems.append(f"빈 route 가 있습니다. id: {_sample(ids[empty_route])}")

    known = set(blind_ids)
    given = set(ids[~empty_id])
    missing = [i for i in blind_ids if i not in given]
    extra = [i for i in ids[~empty_id].unique() if i not in known]
    dup = ids[~empty_id & ids.duplicated()].unique()
    if missing:
        problems.append(f"누락된 id {len(missing)}건: {_sample(missing)}")
    if extra:
        problems.append(f"입력에 없는 id {len(extra)}건: {_sample(extra)}")
    if len(dup):
        problems.append(f"중복된 id {len(dup)}건: {_sample(dup)}")

    bad = ~empty_route & ~routes.isin(ROUTES)
    if bad.any():
        problems.append(f"허용하지 않는 route 가 {int(bad.sum())}건 있습니다. id: {_sample(ids[bad])}")
    return problems


def write_submission(pred_df: pd.DataFrame, blind_df: pd.DataFrame, path: str | Path) -> None:
    """검사를 통과하면 입력 순서대로 UTF-8(BOM 없음) CSV 를 쓴다."""
    problems = validate_submission(pred_df, blind_df)
    if problems:
        raise ValueError("예측 파일 검사 실패: " + " / ".join(problems))
    route_by_id = dict(zip(_text(pred_df["id"]), pred_df["route"]))
    out = pd.DataFrame(
        {"id": blind_df["id"].tolist(), "route": [route_by_id[i] for i in _text(blind_df["id"])]}
    )
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(path, index=False, encoding="utf-8", lineterminator="\n")
