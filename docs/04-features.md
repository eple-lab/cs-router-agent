# 기능 목록

작성: 2026-12-22 · 상태는 **완료**(기준을 정해 확인함), **확인 전**(만들었지만 새 문의로 확인하지 못함), **없음**으로 적는다.

| 번호 | 기능 | 코드 | 테스트 | 상태 |
| --- | --- | --- | --- | --- |
| F-01 | 문의를 다섯 유형으로 분류 | `routers.py` | `test_agent.py` | 완료 |
| F-02 | 확신이 없으면 상담원에게 넘기기 | `graph.py` | `test_agent.py` | 완료 |
| F-03 | 모호한 문의를 한 번 되묻기 | `graph.py`, `conversation.py` | `test_agent.py` | 완료 |
| F-04 | 되묻기 전에 오타를 고쳐 다시 읽기 | `recheck.py` | `test_agent.py` | 완료 |
| F-05 | 상품, 배송, 주문, 반품 조회 | `admin.py` | `test_admin.py` | 완료 |
| F-06 | 조회한 값으로 답변 | `lookup_answer.py` | `test_lookup.py` | 완료, 품질 문제 남음 |
| F-07 | 최근 대화 4번 기억 | `conversation.py` | `test_lookup.py` | 완료 |
| F-08 | 자료에 없는 숫자 막기 | `lookup_answer.py` | `test_lookup.py` | 완료 |
| F-09 | 할 수 없는 처리를 약속하지 않기 | `lookup_answer.py` | `test_lookup.py` | 완료 |
| F-10 | 반품 비용을 경우별로 계산하고, 필요한 금액이 답변에 있는지 값으로 검사 | `fees.py`, `lookup_answer.py` | `test_admin.py`, `test_lookup.py` | 완료 |
| F-11 | 조회로 답할 수 있으면 넘기지 않기 | `graph.py` | `test_lookup.py` | 완료 (24차례에서 1건 넘김) |
| F-12 | 답변 없이 유형과 처리만 보기 | `__main__.py`, `evaluate_dialogs.py` | `test_lookup.py` | **확인 전** (실제 모델로 돌리지 못함) |
| F-13 | 블라인드 문의 예측 파일 만들기 | `submission.py`, `predict.py` | `test_submission.py` | 완료 |
| F-14 | 답변과 정답을 엑셀로 비교 | `export_review.py`, `export_dialogs.py` | 없음 | 만듦 (확인 기준 없음) |
| F-15 | 용건이 두 개면 첫 용건으로 유형 정하기 | `split.py` | `test_agent.py` | 완료 |

## 조회 도구

| 도구 | 알려 주는 것 |
| --- | --- |
| `get_product_detail` | 구성, 소재, 사이즈 실측, 원산지, 재고, 보증서, 주문 제작 여부 |
| `get_product_options` | 고를 수 있는 색상과 사이즈, 낱개 구매 여부, 가격 |
| `get_restock_info` | 재입고 예정일과 확정 여부 |
| `get_shipping_policy` | 배송비, 무료배송 기준과 부족 금액, 당일배송 지역 |
| `get_order_status` | 주문과 배송 단계, 변경할 수 있는지, 접수된 반품 |
| `get_return_status` | 반품 단계, 지난 영업일, 처리 지연 여부 |
| `get_return_policy` | 반품할 수 있는지, 남은 기간, 배송비 |

## 아직 없는 기능
반복 문의와 보상 요구의 이관 규칙, 용건 두 개를 나눠 답하기, 색상·사이즈별 재고, 공휴일을 뺀 영업일 계산, 주문 변경과 환불 처리, 데모 화면.

## 용어

| 말 | 뜻 |
| --- | --- |
| 유형(route) | 문의의 종류. `ORDER_PLACE`, `PRODUCT_INFO`, `SHIPPING`, `RETURN_REFUND`, `OTHER` |
| 처리(action) | 유형을 정한 뒤 하는 일. `HANDLE`, `CLARIFY`, `OUT_OF_SCOPE`, `ESCALATE` |
| 확신도(confidence) | 라우터가 고른 유형을 얼마나 믿는지. 라우터마다 뜻이 다르다 |
| 차례 | 고객의 말 한 번과 그 답 |
| 조정용(dev) | 고칠 때 보면서 쓰는 문의. 점수가 실제보다 높게 나온다 |
| holdout | 다 정한 뒤 한 번만 여는 문의 |
