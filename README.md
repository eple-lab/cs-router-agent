# 모두몰 고객 응대 라우터 에이전트

고객 문의 한 건을 읽고 유형을 분류해 **매뉴얼로 답하거나, 되묻거나, 범위 밖이라고 안내하거나, 상담원에게 넘기는** 에이전트입니다. 모두몰은 가상의 쇼핑몰이고 데이터는 모두 합성입니다.

구조와 평가 원칙은 [MVP 계획](docs/00-mvp-plan.md), 결정 이유는 [결정 기록](docs/decisions/README.md)에 있습니다.

## 실행

[uv](https://docs.astral.sh/uv/)가 필요합니다.

```powershell
uv sync
uv run python scripts/download_data.py
uv run python -m cs_router "배송비 얼마예요?" --router rule --no-answer
```

LLM, Decisions API 라우터와 답변은 OpenAI 키가 필요합니다. `.env.example`을 `.env`로 복사해 키를 넣습니다.

```powershell
uv run python -m cs_router "운동화는 얼마부터 무료배송이에요?"
```

이어서 대화하려면 `--chat`을 붙입니다. "얼마요?"처럼 모호하면 한 번 되묻고 답을 이어받습니다.

```powershell
uv run python -m cs_router --chat
```

상품이나 주문마다 다른 값은 가상 어드민에서 조회해 답합니다. 주문은 `--orders`로 준 번호만 볼 수 있습니다.

```powershell
uv run python -m cs_router --chat --orders O-1001,O-1002
```

답변에 드는 토큰을 아끼려면 `--no-answer`를 붙입니다. 답변 모델을 부르지 않고 유형과 처리까지만 봅니다. 대화 채점에도 쓸 수 있습니다.

```powershell
uv run python -m cs_router --chat --no-answer
uv run python scripts/evaluate_dialogs.py --no-answer
```

## 채점과 테스트

```powershell
uv run python scripts/evaluate.py --router rule --split dev
uv run pytest
```

`--split hard`는 어려운 문의 72건입니다. `--split holdout`은 라우터를 모두 정한 뒤 `--final`을 붙여 한 번만 엽니다.

에이전트의 답변을 정답과 나란히 보려면 엑셀로 만듭니다. 문의 335건을 처리하므로 모델 비용이 듭니다.

```powershell
uv run python scripts/export_review.py
```

## 점수 (macro F1)

| 라우터 | 조정용 76건 | 어려운 문의 72건 | holdout 77건 |
| --- | --- | --- | --- |
| 규칙 | 0.717 | 0.536 | 0.609 (규칙 추가 전) |
| LLM + 비슷한 예시 + 세부 기준 | 0.987 | 0.813 | **0.935** |
| Decisions API + 비슷한 예시 + 세부 기준 | 0.974 | 0.763 | 0.896 |

규칙에는 나중에 주문 표현(`부탁드려요`, `넣어주시면`, `해주세요`, `주문하고`)을 더했습니다. 조정용은 0.663에서 0.717로 올랐고 어려운 문의는 0.528에서 0.536으로 비슷했습니다(정답 수는 45건에서 44건). "네 그렇게 진행해주세요"처럼 무엇을 말하는지 알 수 없는 문의까지 주문으로 보기 때문입니다. holdout은 다시 열지 않았으므로 표의 0.609는 더하기 전 점수입니다.

세부 기준은 앞의 두 묶음을 보고 썼으므로 holdout 점수가 실제 실력에 가깝습니다. 비교 과정과 선택 이유는 [결정 0003](docs/decisions/0003-router-choice.md)에 있습니다.

## 되묻기 평가

개발 중에 보지 않은 문의 50건을 한 번 채점했습니다. 모호한 문의 18/20, 범위 밖 10/10, 대화 8/10은 기준을 넘었고, **오타가 심한 짧은 문의는 7/10으로 기준(9)에 미달**했습니다.

그래서 되묻기 직전에 LLM이 오타를 고쳐 다시 읽게 했고, 새 문의 30건에서 오타 문의 17/20(기준 17), 모호한 문의 9/10(기준 9)이었습니다. 자세한 내용은 [되묻기 계획](docs/01-clarify-plan.md) 5~6절에 있습니다.

## 어드민 조회 평가

개발 중에 보지 않은 대화 16개를 한 번 채점해 **6개를 통과했고, 기준(13)에 미달**했습니다. 근거 없는 숫자와 허용하지 않은 주문 조회는 없었습니다.

드러난 문제를 고치고 새로 만든 대화 16개로 다시 채점해 **13개(기준 13)** 를 통과했습니다. 새 평가는 뜻이 같은 표현을 함께 인정하므로 첫 점수와 바로 비교할 수 없습니다. 답변을 매뉴얼과 대조한 독립 검토에서는 16개 중 9개만 모든 답이 맞았습니다. 그중 할 수 없는 처리를 해 줄 것처럼 말하는 문제는 고쳤고, 새 고객 대화 22차례에서 0건이었습니다. 비용 안내를 빠뜨리는 문제 등은 남아 있습니다. 자세한 내용은 [어드민 조회 계획](docs/02-admin-lookup-plan.md) 5~7절에 있습니다.

## 아직 없는 것

반복 문의·보상 요구 이관, 주문 변경·환불 처리, 답변 문장 평가, 데모 화면은 다음 단계입니다. 상담원 이관은 안내 문장까지만 만들고 실제 시스템에는 연결하지 않습니다.

## 데이터 출처

[modumall-agent-data](https://github.com/88chacha/modumall-agent-data)의 합성 데이터를 내려받아 씁니다. 저장소에는 데이터를 포함하지 않습니다.
