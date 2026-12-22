"""반품·교환 비용을 경우별로 계산하고, 답변에 꼭 있어야 할 금액이 있는지 본다.

하는 일
1. 단순 변심인지 하자인지, 전부인지 일부인지에 따라 고객이 낼 배송비와 환불액을 계산한다.
2. 하자·오배송은 검품 전에 정해지지 않으므로, 확인된 때와 아닌 때를 모두 돌려준다.
3. 모델이 표시한 경우에 맞춰 필요한 금액과 조건을 정하고, 답변에 없는 것을 문장으로 돌려준다.

근거: 매뉴얼 5.3, 6.1, 6.4 · docs/decisions/0017-fees-in-code.md

이력
2026-12-23  eple  처음 작성 — 비용표와 값 검사
2026-12-23  eple  바꿀 수 없는 주문에 수령 후 신청 기간과 비용이 있는지 검사
"""

from __future__ import annotations

import re

WHOLE = 5000  # 매뉴얼 6.1 전체 반품(왕복)
PART = 2500  # 매뉴얼 6.1 부분 반품(편도)
NOT_FAULT = 5000  # 매뉴얼 6.4 검품 결과 하자가 아닌 경우. 일부만 반품해도 같다(결정 0017)
OTHER_COURIER = "롯데택배만 착불로 보낼 수 있음. 다른 택배사는 반드시 선불로 보내고, 지정 운임을 넘는 금액은 고객 부담"  # 매뉴얼 5.3
FAULT = re.compile(r"하자|불량|파손|오배송|오표기|다름|다른")


def return_costs(amount: int | None = None, unit: int | None = None, quantity: int | None = None) -> dict:
    """경우별 비용. 금액과 수량을 알면 환불액도 계산한다. 환불액은 상품 금액에서 배송비를 뺀 값이다."""
    refund = (lambda fee: {}) if amount is None else (lambda fee: {"refund": amount - fee})
    costs = {
        "change_of_mind_whole": {"customer_pays": WHOLE, **refund(WHOLE), "basis": "단순 변심·사이즈, 전부 반품"},
        "change_of_mind_part": {"customer_pays": PART, "basis": "단순 변심·사이즈, 일부만 반품"},
        "fault_confirmed": {"customer_pays": 0, "basis": "검품에서 하자·오배송·오표기로 확인되면 모두몰 부담"},
        "fault_not_confirmed": {"customer_pays": NOT_FAULT, "basis": "검품 결과 하자가 아니면 고객 부담(왕복)"},
        "other_courier": OTHER_COURIER,
    }
    if quantity == 1:
        costs.pop("change_of_mind_part")  # 하나뿐이면 일부 반품이 없다
        costs["fault_confirmed"].update(refund(0))
        costs["fault_not_confirmed"].update(refund(NOT_FAULT))
    elif quantity and unit is not None:
        costs["change_of_mind_part"]["refund_by_quantity"] = {f"{n}개": unit * n - PART for n in range(1, quantity)}
        costs["fault_confirmed"]["refund_by_quantity"] = {f"{n}개": unit * n for n in range(1, quantity + 1)}
        costs["fault_not_confirmed"]["refund_by_quantity"] = {f"{n}개": unit * n - NOT_FAULT for n in range(1, quantity + 1)}
    return costs


def open_return_costs(record: dict, costs: dict) -> dict:
    """접수된 건의 비용. 정해졌으면 그 값을, 아니면 접수 사유에 맞는 경우만 남긴다."""
    fault = FAULT.search(record.get("reason_stated") or "") is not None
    if record.get("return_fee") is not None and not (fault and record.get("inspection_result") is None):
        settled = {"customer_pays": record["return_fee"], "basis": "이 반품 건에 정해진 금액"}
        if record.get("refund_amount") is not None:
            settled["refund"] = record["refund_amount"]
        return {"settled": settled, "other_courier": costs["other_courier"]}
    if fault:
        keep = ["fault_confirmed", "fault_not_confirmed"]
    else:
        scope = {"전체": ["change_of_mind_whole"], "부분": ["change_of_mind_part"]}
        keep = scope.get(record.get("return_scope"), ["change_of_mind_whole", "change_of_mind_part"])
    return {k: v for k, v in costs.items() if k in (*keep, "other_courier")}


def missing_after_delivery(after: dict, said: set[float], message: str) -> list[str]:
    """주문을 바꿀 수 없을 때 알려야 할 다음 방법(매뉴얼 2.4) 중 답변에 없는 것."""
    lines, days = [], after["window_days"]
    if not re.search(rf"(?<!\d){days}\s?일\s?(이내|안|내|동안)", message):
        unopened = " 미개봉 상태로" if after.get("requires_unopened") else ""
        lines.append(f"상품을 받으신 뒤 {after['basis']}로부터 {days}일 이내에{unopened} 교환·반품을 신청하실 수 있습니다.")
    if WHOLE not in said:
        lines.append(f"단순 변심으로 전부 교환·반품하시면 왕복 배송비 {won(WHOLE)}이 듭니다.")
    return lines


def won(value: int) -> str:
    return f"{value:,}원"


def _refunds(case: dict) -> dict:
    """환불액 -> 앞에 붙일 말."""
    if "refund" in case:
        return {case["refund"]: ""}
    return {v: f"{n} 반품하면 " for n, v in case.get("refund_by_quantity", {}).items()}


def missing_costs(costs: dict, reason: str, part: str, asks_refund: bool, other_courier: bool,
                  said: set[float], message: str) -> list[str]:
    """필요한데 답변에 없는 내용을 고객에게 보낼 문장으로 돌려준다. 비어 있으면 빠진 것이 없다."""
    lines = []
    if reason != "none":
        if "settled" in costs:
            cases = ["settled"]
        elif reason == "fault":
            cases = ["fault_not_confirmed"]
        elif reason == "change" and part in ("whole", "part"):
            cases = [f"change_of_mind_{part}"]
        else:
            cases = ["change_of_mind_whole", "change_of_mind_part"]
        cases = [c for c in cases if c in costs] or [c for c in costs if c != "other_courier" and c != "fault_confirmed"][:1]
        words = {
            "settled": "이 반품 건의 배송비는 {}입니다.",
            "fault_not_confirmed": "검품에서 하자나 오배송으로 확인되지 않으면 왕복 배송비 {}을 고객님이 부담하시게 됩니다.",
            "change_of_mind_whole": "전부 반품하시면 왕복 배송비 {}이 듭니다.",
            "change_of_mind_part": "일부만 반품하시면 배송비 {}이 듭니다.",
        }
        for name in cases:
            if costs[name]["customer_pays"] not in said:
                lines.append(words[name].format(won(costs[name]["customer_pays"])))
        if asks_refund and len(cases) == 1:
            refunds = _refunds(costs[cases[0]])
            if refunds and not said & set(refunds):
                lead = "이 경우 환불 금액은 " if cases[0] == "fault_not_confirmed" else "환불 금액은 "
                lines.append(lead + ", ".join(f"{word}{won(value)}" for value, word in refunds.items()) + "입니다.")
    if other_courier and not re.search(r"(지정\s?운임|운임을\s?넘|초과)", message):
        lines.append("롯데택배가 아닌 택배사는 선불로 보내셔야 하며, 지정 운임을 넘는 금액은 고객님 부담입니다.")
    return lines
