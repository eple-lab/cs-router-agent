"""라우터를 여러 문의에 돌리고 점수를 낸다.

하는 일
1. 동시 실행 수를 제한해 문의마다 따로 분류하고, 실패한 건만 다시 시도한다.
2. macro F1, 혼동 행렬, 확신도 기준별 자동 처리 비율을 계산한다.
3. 끝까지 실패한 문의를 OTHER로 바꾸지 않는다. 실패가 있으면 점수를 내지 않는다.

근거: docs/00-mvp-plan.md 3절 "문의가 여러 개일 때", 4절

이력
2026-12-22  eple  처음 작성 — 여러 문의 실행과 채점
2026-12-22  eple  결과에 되묻기 확률(unclear) 추가
2026-12-22  eple  재확인 호출이 실패한 문의도 실패로 셈
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score

from cs_router.data import ROUTES
from cs_router.routers import Classifier



def classify_many(classify: Classifier, questions, workers: int = 8, attempts: int = 3, wait: float = 1.0) -> pd.DataFrame:
    """문의 순서를 지켜 분류한다. 끝까지 실패한 건은 error 열에 남긴다."""

    def one(question: str) -> dict:
        for attempt in range(attempts):
            try:
                result = classify({"question": question})
                if result["route"] not in ROUTES:
                    raise ValueError("허용하지 않은 유형")
                if "호출 실패" in result["reason"]:  # 재확인이 실패한 결과는 점수로 쓰지 않는다
                    raise RuntimeError("재확인 호출 실패")
                return {"pred": result["route"], "confidence": result["confidence"], "reason": result["reason"], "unclear": result.get("unclear"), "error": ""}
            except Exception as error:
                name = type(error).__name__
                if attempt + 1 < attempts:
                    time.sleep(wait * 2**attempt)
        return {"pred": None, "confidence": None, "reason": "", "unclear": None, "error": name}

    with ThreadPoolExecutor(workers) as pool:
        return pd.DataFrame(list(pool.map(one, questions)), columns=["pred", "confidence", "reason", "unclear", "error"])


def score(result: pd.DataFrame) -> dict:
    """route와 pred를 비교한다. 실패가 있으면 점수를 내지 않는다."""
    failed = int(result["pred"].isna().sum())
    if failed:
        raise RuntimeError(f"분류에 실패한 문의가 {failed}건 있어 채점하지 않습니다.")
    return {
        "n": len(result),
        "accuracy": accuracy_score(result["route"], result["pred"]),
        "macro_f1": f1_score(result["route"], result["pred"], labels=ROUTES, average="macro", zero_division=0),
    }


def matrix(result: pd.DataFrame) -> pd.DataFrame:
    """혼동 행렬. 행은 정답, 열은 예측."""
    return pd.DataFrame(confusion_matrix(result["route"], result["pred"], labels=ROUTES), index=ROUTES, columns=ROUTES)


def threshold_table(result: pd.DataFrame, thresholds=(0, 0.3, 0.5, 0.7, 0.9)) -> pd.DataFrame:
    """확신도 기준별 자동 처리 비율과 그중 맞힌 비율."""
    rows = []
    for t in thresholds:
        auto = result[(result["confidence"] >= t) & (result["pred"] != "OTHER")]
        rows.append({"기준": t, "자동 처리": len(auto) / len(result), "자동 처리 정확도": (auto["pred"] == auto["route"]).mean() if len(auto) else None})
    return pd.DataFrame(rows)
