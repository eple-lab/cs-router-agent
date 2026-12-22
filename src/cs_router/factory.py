"""이름으로 라우터와 예시를 골라 만든다.

하는 일
1. rule은 키 없이, 나머지는 .env의 OPENAI_API_KEY로 만든다.
2. 예시는 none, fewshot, similar 중에서 고른다. holdout은 따로 허락할 때만 섞는다.
3. 키 값은 출력하지 않는다.

근거: docs/00-mvp-plan.md 6절 · docs/decisions/0003-router-choice.md

이력
2026-12-22  eple  처음 작성 — 라우터 고르기와 키 확인
2026-12-22  eple  답이 갈린 문의를 재판정하는 judge 추가
2026-12-22  eple  LLM 5번 다수결 vote 추가
2026-12-22  eple  되묻기 판단 선택(clarify) 추가
2026-12-22  eple  되묻기 직전에 LLM이 다시 확인하게 연결
2026-12-22  eple  용건 나누기 선택(intent) 추가
2026-12-23  eple  LLM 라우터에도 되묻기와 용건 나누기 허용, 바꾸기 전 기준(before) 추가
"""

from __future__ import annotations

import os

from cs_router.judge import make_judge_classifier
from cs_router.recheck import make_recheck_classifier
from cs_router.routers import DETAIL_GUIDE, DETAIL_GUIDE_BEFORE, Classifier, Examples, add_signals, make_decision_classifier, make_llm_classifier, rule_classify
from cs_router.split import make_split_classifier
from cs_router.vote import make_vote_classifier

ROUTER_NAMES = ("rule", "llm", "decision", "judge", "vote")
JUDGE_MODEL = "gpt-5.6-terra"


def make_client():
    """OpenAI 클라이언트를 만든다. .env를 읽고, 키가 없으면 안내하고 끝낸다(SystemExit)."""
    from dotenv import load_dotenv
    from openai import OpenAI

    load_dotenv()
    if not os.environ.get("OPENAI_API_KEY", "").strip():
        raise SystemExit("OPENAI_API_KEY가 없습니다. .env.example을 .env로 복사해 키를 넣어 주세요.")
    return OpenAI(timeout=60, max_retries=2)


def pick_examples(kind: str, labeled, hard, use_holdout: bool = False) -> Examples:
    """none, fewshot(고정 40건), similar(문의마다 비슷한 것). holdout은 최종 예측에서만 섞는다."""
    if kind == "none":
        return ()
    if kind == "fewshot":
        shots = labeled[labeled["split"] == "fewshot"]
        return list(zip(shots["question"], shots["route"]))
    import pandas as pd

    from cs_router.examples import SimilarExamples

    known = labeled if use_holdout else labeled[labeled["split"] != "holdout"]
    return SimilarExamples(pd.concat([known, hard])[["question", "route"]])


def make_classifier(name: str, examples: Examples = (), detail: bool = False, clarify: bool = False,
                    intent: bool = False, before: bool = False) -> Classifier:
    """이름에 맞는 분류기를 만든다. rule은 예시와 세부 기준을 쓰지 않는다. clarify는 decision과 llm만, intent는 clarify와 함께만 된다.
    before면 매뉴얼에 맞춰 바꾸기 전의 세부 기준을 쓴다."""
    if clarify and name not in ("decision", "llm"):
        raise SystemExit("되묻기 판단은 decision과 llm 라우터에서만 할 수 있습니다.")
    if intent and not clarify:
        raise SystemExit("용건 나누기는 되묻기 판단(clarify)과 함께만 쓸 수 있습니다.")
    if before:
        detail = DETAIL_GUIDE_BEFORE
    if name == "rule":
        return rule_classify
    if name == "vote":
        return make_vote_classifier(make_llm_classifier(make_client(), examples, detail))
    if name == "judge":
        client = make_client()
        return make_judge_classifier(
            make_llm_classifier(client, examples, detail),
            make_decision_classifier(client, examples, detail),
            make_llm_classifier(client, examples, detail, model=JUDGE_MODEL),
        )
    if clarify:
        client = make_client()
        if name == "llm":
            first = add_signals(make_llm_classifier(client, examples, detail), client)
        else:
            first = make_decision_classifier(client, examples, detail, ask_unclear=True, ask_two=intent)
        routed = make_recheck_classifier(first, client, detail=detail if isinstance(detail, str) else DETAIL_GUIDE)
        return make_split_classifier(routed, client) if intent else routed
    make = {"llm": make_llm_classifier, "decision": make_decision_classifier}[name]
    return make(make_client(), examples, detail)
