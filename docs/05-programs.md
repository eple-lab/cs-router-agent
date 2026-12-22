# 프로그램 목록

작성: 2026-12-22 · 비용 칸은 OpenAI API를 부르는지다.

## 실행

| 명령 | 하는 일 | 비용 |
| --- | --- | --- |
| `python -m cs_router "문의"` | 문의 한 건 처리 | 있음 |
| `python -m cs_router --chat` | 이어서 대화. 빈 줄을 넣으면 끝 | 있음 |
| `… --orders O-1001` | 이 고객이 볼 수 있는 주문번호 | |
| `… --no-answer` | 답변 없이 유형과 처리만 | 적음 |
| `… --router rule --no-answer` | 키 없이 규칙으로만 분류 | **없음** |

모든 명령 앞에 `uv run`을 붙인다.

## 스크립트

| 파일 | 하는 일 | 비용 | 상태 |
| --- | --- | --- | --- |
| `download_data.py` | 데이터를 내려받고 해시 확인 | 없음 | 사용 중 |
| `evaluate.py` | 라우터 채점. 분류만 한다 | 규칙은 없음 | 사용 중 |
| `evaluate_clarify.py` | 되묻기와 오타 문의 채점 | 있음 | 평가 끝남 |
| `evaluate_dialogs.py` | 대화 채점 | **많음**. `--no-answer`면 적음 | 사용 중 |
| `predict.py` | 블라인드 문의 예측 파일 | 있음 | 사용 중 |
| `export_dialogs.py` | 대화 채점 결과를 엑셀로 | 없음 | 사용 중 |
| `export_review.py` | 정답 문의 335건의 답변을 엑셀로 | **많음** | 주의: 어드민 조회가 없던 때의 답변기(`answer.py`)를 쓴다 |

## 라우터

| 이름 | 방법 | 상태 |
| --- | --- | --- |
| `rule` | 매뉴얼에서 뽑은 규칙 | 비교 기준. 키가 필요 없다 |
| `decision` | Decisions API | **에이전트의 기본** |
| `llm` | LLM이 정해진 형식으로 답함 | 비교용. 블라인드 예측도 `decision`으로 바꿨다 |
| `judge` | 답이 갈리면 상위 모델이 다시 고름 | 버림([0004](decisions/0004-judge-not-adopted.md)). 비교용으로 남김 |
| `vote` | 다섯 번 물어 다수결 | 버림([0005](decisions/0005-vote-not-adopted.md)). 비교용으로 남김 |

## 평가 파일

| 파일 | 내용 | 열었나 |
| --- | --- | --- |
| `eval/clarify_cases.json` | 되묻기 문의 40건, 대화 10개 | 예 |
| `eval/typo_cases.json` | 오타와 모호한 문의 30건 | 예 |
| `eval/dialog_split.json` | 대화 정답셋을 조정용 17, 평가용 17로 나눈 목록 | 예 |
| `eval/dialog_cases.json` | 새 대화 16개와 정답 | 예 |
| `eval/action_cases.json` | 처리 요청 대화 12개. 고객의 말만 있음 | 예 |
| `eval/cost_cases.json` | 비용 안내 대화 14개. 고객의 말만 있음 | 고객의 말만 봄. 답변은 아직 없음 |
