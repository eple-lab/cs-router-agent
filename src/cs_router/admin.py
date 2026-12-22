"""상품·주문·반품 값을 목 데이터에서 읽기 전용으로 조회한다.

하는 일
1. 목 데이터를 불러오면서 "$"로 시작하는 키와 주문·반품의 note(미리 적어 둔 결론)를 지운다.
2. LLM이 도구로 부를 조회 7가지(상품 상세·옵션·재입고, 배송, 주문, 반품 현황·정책)를 제공한다.
3. 남은 일수, 배송비, 반품 비용(fees.py), 변경 가능 여부는 기준일(as_of_date)로 코드가 계산한다.
4. 허용되지 않은 주문과 없는 주문은 똑같이 "조회할 수 없는 주문번호"로 답한다.
5. 값을 바꾸는 기능은 없고, 돌려주는 값은 원본의 복사본이다.

근거: docs/02-admin-lookup-plan.md

이력
2026-12-22  eple  처음 작성 — 어드민 조회 도구
2026-12-22  eple  상세와 옵션의 값 나누기, 주문에 접수된 반품 표시
2026-12-22  eple  상품 이름을 뺀 글(without_names) 추가
2026-12-23  eple  반품 비용과 수량을 바꿀 때의 금액을 경우별로 계산
2026-12-23  eple  주문 제작 상품에는 수령 후 교환·반품을 안내하지 않음
"""

from __future__ import annotations

import copy
import json
import re
from datetime import date, timedelta
from pathlib import Path

from cs_router.fees import open_return_costs, return_costs

BASE_SHIPPING_FEE = 2500  # 매뉴얼 4.1
SLA_BUSINESS_DAYS = 7  # 매뉴얼 7.2
MAX_TEXT = 100  # 도구 인자 글자 수 상한
MAX_AMOUNT = 100_000_000  # 결제 금액 상한
REGIONS = ["수도권", "수도권외", "제주도서산간"]
NOT_SHIPPED = {"결제완료", "출고대기", "제작중"}
NO_CHANGE = {"배송중", "배송완료", "반품진행", "교환진행", "취소"}
DONE_STAGES = {"환불완료", "완료"}
STOCK_SCOPE = "모든 옵션을 합친 재고. 특정 색상·사이즈가 있는지는 알 수 없으니 재입고 정보를 확인"
DEFECT_RULE = "하자·오배송은 기간과 무관하게 접수"
OPENED_RULE = ". 개봉한 화장품이 하자일 때의 기준은 매뉴얼에 없으니 상담원 확인 필요"

ORDER_DENIED = "조회할 수 없는 주문번호"
NOT_FOUND = "상품을 찾지 못함"
BAD_ARGS = "입력값이 올바르지 않음"


def load_admin(path: str | Path = "data/mockdata_modumall.json") -> dict:
    """목 데이터를 읽는다. 없거나 깨졌으면 파일 이름만 담은 ValueError."""
    path = Path(path)
    try:
        data = _drop_hints(json.loads(path.read_text(encoding="utf-8-sig")))
        date.fromisoformat(data["as_of_date"])
        for key in ("categories", "same_day_delivery", "products", "orders", "returns", "restock"):
            data[key]
        for row in data["orders"] + data["returns"]:
            row.pop("note", None)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise ValueError(f"어드민 데이터를 읽을 수 없습니다: {path.name}") from None
    return data


def _drop_hints(value):
    if isinstance(value, dict):
        return {k: _drop_hints(v) for k, v in value.items() if not k.startswith("$")}
    if isinstance(value, list):
        return [_drop_hints(v) for v in value]
    return value


def _tool(name: str, description: str, properties: dict) -> dict:
    return {
        "type": "function",
        "name": name,
        "description": description,
        "parameters": {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
        "strict": True,
    }


_PRODUCT = {"type": "string", "description": "상품명 또는 상품 ID"}
_ORDER = {"type": "string", "description": "주문번호 (예: O-1001)"}

TOOLS = [
    _tool("get_product_detail", "상품 상세: 구성, 소재, 사이즈 실측과 매칭, 원산지, 재고·품절, 보증서, 주문 제작 여부와 기간", {"product": _PRODUCT}),
    _tool("get_product_options", "판매 옵션: 고를 수 있는 색상·사이즈, 세트·낱개 구매 가능 여부, 가격", {"product": _PRODUCT}),
    _tool("get_restock_info", "재입고 예정과 확정 여부", {"product": _PRODUCT}),
    _tool(
        "get_shipping_policy",
        "배송비, 무료배송 기준액과 부족 금액, 지역별 당일배송",
        {
            "product": {"type": ["string", "null"], "description": "상품명 또는 상품 ID"},
            "order_amount": {"type": ["integer", "null"], "description": "고객이 말한 결제 금액(원). 말하지 않았으면 null"},
            "quantity": {"type": ["integer", "null"], "description": "살 개수. 금액을 모를 때 상품 가격에 곱한다"},
            "address_region": {"type": ["string", "null"], "enum": [*REGIONS, None], "description": "배송 지역"},
        },
    ),
    _tool("get_order_status", "주문·배송 단계, 변경 가능 여부, 접수된 반품·교환이 있는지", {"order_id": _ORDER}),
    _tool("get_return_status", "반품·교환 진행 단계, 경과 영업일, 처리 지연 여부", {"order_id": _ORDER}),
    _tool(
        "get_return_policy",
        "반품 가능 기간, 남은 일수, 가능 여부. 주문번호나 상품 중 하나는 필요",
        {
            "order_id": {"type": ["string", "null"], "description": "주문번호"},
            "product": {"type": ["string", "null"], "description": "상품명 또는 상품 ID"},
        },
    ),
]


class LookupFailed(Exception):
    """조회 실패. 고객에게 보여도 되는 내용만 담는다."""

    def __init__(self, message: str, **extra):
        super().__init__(message)
        self.result = {"error": message, **extra}


def _plain(text: str) -> str:
    return re.sub(r"[\s·()（）]", "", text).lower()


def _reverse(matching: dict) -> dict:
    """{"80A": "팬티 95"}를 {"팬티 95": ["80A", ...]}로 뒤집는다."""
    result: dict = {}
    for size, match in matching.items():
        result.setdefault(match, []).append(size)
    return result


def _pick(source: dict, *keys: str) -> dict:
    return {k: source[k] for k in keys if k in source}


def _order_key(text: str) -> str | None:
    """'o-1005', 'O1005', '1005'를 'O-1005'로 맞춘다."""
    found = re.fullmatch(r"[Oo]?-?([0-9]{1,10})", text.strip())
    return f"O-{found[1]}" if found else None


def _business_days(start: date, end: date) -> int:
    """start 다음 날부터 end까지의 평일 수."""
    days = (start + timedelta(n) for n in range(1, (end - start).days + 1))
    return sum(day.weekday() < 5 for day in days)


class Admin:
    """대화 하나에서 쓰는 조회 창구. allowed_orders에 있는 주문만 보여 준다."""

    def __init__(self, data: dict, allowed_orders=()):
        self.data = data
        self.today = date.fromisoformat(data["as_of_date"])
        self.allowed = {_order_key(str(o)) for o in allowed_orders} - {None}
        self.log: list[dict] = []

    def call(self, name: str, args: dict) -> dict:
        """도구 하나를 실행한다. 예외를 내지 않고 실패는 {"error": ...}로 돌려준다."""
        try:
            result = copy.deepcopy(self._run(name, args))
        except LookupFailed as failed:
            result = copy.deepcopy(failed.result)
        except Exception:  # 내부 정보를 밖에 내지 않는다
            result = {"error": "조회 중 문제가 발생함"}
        try:
            logged = copy.deepcopy(args)
        except Exception:
            logged = None
        self.log.append({"name": name, "args": logged, "result": copy.deepcopy(result)})
        return result

    def _run(self, name, args) -> dict:
        tool = next((t for t in TOOLS if t["name"] == name), None)
        if tool is None:
            raise LookupFailed("없는 조회 기능")
        properties = tool["parameters"]["properties"]
        if not isinstance(args, dict) or set(args) - set(properties):
            raise LookupFailed(BAD_ARGS)

        values = {}
        for key, spec in properties.items():
            value = args.get(key)
            types = spec["type"] if isinstance(spec["type"], list) else [spec["type"]]
            if value is None:
                valid = "null" in types
            elif "integer" in types:
                valid = type(value) is int and 0 <= value <= MAX_AMOUNT
            else:
                valid = isinstance(value, str) and 0 < len(value.strip()) <= MAX_TEXT
                valid = valid and ("enum" not in spec or value in spec["enum"])
            if not valid:
                raise LookupFailed(BAD_ARGS)
            values[key] = value
        return getattr(self, "_" + name)(**values)

    def mentions(self, text: str) -> bool:
        """글에 등록된 상품 이름이 그대로 들어 있는가."""
        return any(_plain(p["name"]) in _plain(text) for p in self.data["products"])

    def without_names(self, text: str) -> str:
        """글에서 등록된 상품 이름을 뺀다. 띄어쓰기도 함께 없어진다."""
        text = _plain(text)
        for name in sorted((_plain(p["name"]) for p in self.data["products"]), key=len, reverse=True):
            text = text.replace(name, "")
        return text

    # 찾기

    def _product(self, text: str) -> dict:
        products = self.data["products"]
        for product in products:
            if product["product_id"].lower() == text.strip().lower():
                return product
        query = _plain(text)
        found = [p for p in products if _plain(p["name"]) == query]
        if not found and len(query) >= 2:  # 한 글자로는 고르지 않는다
            found = [p for p in products if query in _plain(p["name"]) or _plain(p["name"]) in query]
        if not found:
            found = self._by_words(text)
        if not found:
            raise LookupFailed(NOT_FOUND)
        if len(found) > 1:
            raise LookupFailed("여러 상품이 있음", candidates=[p["name"] for p in found])
        return found[0]

    def _by_words(self, text: str) -> list[dict]:
        """낱말이 전부, 또는 두 개 이상 이름에 들어 있는 상품. '세트'처럼 흔한 말은 뺀다."""
        words = {w.lower() for w in re.split(r"[\s·()（）]+", text) if len(w) >= 2 and w != "세트"}
        scores = [(sum(w in _plain(p["name"]) for w in words), p) for p in self.data["products"]]
        scores = [(n, p) for n, p in scores if n and (n == len(words) or n >= 2)]
        best = max((n for n, _ in scores), default=0)
        return [p for n, p in scores if n == best]

    def _order(self, order_id: str) -> dict:
        key = _order_key(order_id)
        if key in self.allowed:
            for order in self.data["orders"]:
                if order["order_id"] == key:
                    return order
        raise LookupFailed(ORDER_DENIED)

    def _returns_of(self, order_id: str) -> list[dict]:
        return [r for r in self.data["returns"] if r["order_id"] == order_id]

    def _category(self, product: dict) -> dict:
        return self.data["categories"][product["category"]]

    # 상품

    def _get_product_detail(self, product: str) -> dict:
        found = self._product(product)
        detail = _pick(
            found, "product_id", "name", "price", "stock", "stock_note", "is_set", "components",
            "material", "material_note", "origin", "has_quality_cert", "made_to_order",
            "size_chart", "size_matching", "made_to_order_days", "return_allowed", "return_blocked_reason", "soldout", "soldout_note",
        )
        if found.get("size_matching"):  # 거꾸로 찾다가 하나를 빠뜨리지 않게 뒤집은 표도 준다
            detail["sizes_by_match"] = _reverse(found["size_matching"])
        return {**detail, "category": self._category(found)["label"], "stock_scope": STOCK_SCOPE}

    def _get_product_options(self, product: str) -> dict:
        result = _pick(
            self._product(product), "product_id", "name", "options", "is_set", "individual_purchase_allowed",
            "individual_purchase_note", "price", "individual_prices", "made_to_order", "size_matching",
        )
        if result.get("size_matching"):
            result["sizes_by_match"] = _reverse(result["size_matching"])
        return {**result, "stock": "상품 상세에서 확인"}

    def _get_restock_info(self, product: str) -> dict:
        found = self._product(product)
        base = {"product_id": found["product_id"], "name": found["name"], "stock": found["stock"]}
        for entry in self.data["restock"]:
            if entry["product_id"] == found["product_id"]:
                result = {**base, **entry, "registered": True}
                if not entry["is_soldout"]:  # 상품 전체는 팔고 있고, 적힌 옵션만 입고를 기다린다
                    result["option_status"] = "expected_note에 적힌 옵션은 지금 살 수 없고 입고 예정. 다른 옵션은 판매 중"
                return result
        soldout = bool(found.get("soldout")) or found["stock"] == 0
        return {**base, "is_soldout": soldout, "registered": False, "message": "등록된 재입고 예정 없음"}

    # 배송

    def _get_shipping_policy(self, product: str | None, order_amount: int | None, quantity: int | None,
                             address_region: str | None) -> dict:
        result = {"base_fee": BASE_SHIPPING_FEE}
        if product is None:
            result["hint"] = "무료배송 기준액은 상품마다 다르므로 상품명이 필요함"
            if order_amount is not None:
                result["order_amount"] = order_amount
        else:
            found = self._product(product)
            category = self._category(found)
            threshold = found.get("free_shipping_threshold", category["free_shipping_threshold"])
            amount = found["price"] * (quantity or 1) if order_amount is None else order_amount
            free = threshold is not None and amount >= threshold
            result.update(
                product_id=found["product_id"],
                name=found["name"],
                category=category["label"],
                free_shipping_eligible=threshold is not None,
                free_shipping_threshold=threshold,
                order_amount=amount,
                free_shipping=free,
                shortage=0 if free or threshold is None else threshold - amount,
                shipping_fee=0 if free else BASE_SHIPPING_FEE,
            )
            if threshold is None and "free_shipping_note" in category:
                result["free_shipping_note"] = category["free_shipping_note"]
        if address_region is not None:
            same_day = self.data["same_day_delivery"][address_region]
            result["same_day"] = {"region": address_region, "extra_fee": 0, **same_day}
        return result

    # 주문·반품

    def _get_order_status(self, order_id: str) -> dict:
        order = self._order(order_id)
        result = dict(order)
        if order.get("order_amount") is not None and order.get("shipping_fee") is not None:  # 다른 사이트 주문에는 금액이 없다
            result["paid_total"] = order["order_amount"] + order["shipping_fee"]
        if order["status"] in NOT_SHIPPED:
            result.pop("tracking_no", None)
        result["can_change"] = not order.get("invoice_printed", True) and order["status"] not in NO_CHANGE
        if not result["can_change"] and order["status"] == "배송중":  # 매뉴얼 2.4: 수령 후 절차와 비용까지 안내
            product = self._product(order["items"][0]["product_id"])
            category = self._category(product)
            if not product["made_to_order"] and product.get("return_allowed") is not False:  # 주문 제작은 받은 뒤에도 안 된다
                result["after_delivery_return"] = {
                    "window_days": category["return_window_days"], "basis": category["return_window_basis"],
                    "requires_unopened": category["requires_unopened"], "return_costs": self._costs(order),
                }
        if result["can_change"] and len(order["items"]) == 1:
            result["if_quantity_changed"] = self._quantity_costs(order)
        # 고객이 말하지 않아도 이미 접수된 건을 알 수 있게 한다. 자세한 단계는 반품 조회로 본다
        result["open_return"] = [
            _pick(r, "type", "reason_stated", "requested_at", "stage", "shipping_fee_bearer")
            for r in self._returns_of(order["order_id"]) if r["stage"] not in DONE_STAGES
        ]
        result["refund_info_available"] = not order.get("is_external_channel", False)
        return result

    def _get_return_status(self, order_id: str) -> dict:
        order = self._order(order_id)
        records = self._returns_of(order["order_id"])
        if order.get("is_external_channel"):
            return _pick(order, "order_id", "is_external_channel", "external_channel_name")
        if not records:
            raise LookupFailed("반품·교환 접수 내역 없음")
        record = max(records, key=lambda r: r["requested_at"])
        elapsed = _business_days(date.fromisoformat(record["requested_at"]), self.today)
        return {
            **record,
            "return_costs": open_return_costs(record, self._costs(order)),
            "current_stage": record["stage"],
            "elapsed_business_days": elapsed,
            "over_sla": elapsed > SLA_BUSINESS_DAYS and record["stage"] not in DONE_STAGES,
        }

    def _get_return_policy(self, order_id: str | None, product: str | None) -> dict:
        if order_id is None:
            if product is None:
                raise LookupFailed("주문번호나 상품명이 필요함")
            return self._general_policy(self._product(product))

        order = self._order(order_id)
        ids = [item["product_id"] for item in order["items"]]
        if product is not None:
            found = self._product(product)
            if found["product_id"] not in ids:
                raise LookupFailed("해당 주문에 없는 상품")
        elif len(ids) == 1:
            found = self._product(ids[0])
        else:
            raise LookupFailed("여러 상품이 있음", candidates=[i["name"] for i in order["items"]])

        result = self._general_policy(found)
        window = result["return_window_days"]
        made_to_order = found["made_to_order"]
        started = order.get("delivered_at" if result["return_window_basis"] == "수령일" else "ordered_at")
        elapsed = days_left = deadline = within = None
        if started:
            start = date.fromisoformat(started[:10])
            elapsed = (self.today - start).days
            days_left = max(window - elapsed, 0)
            deadline = (start + timedelta(window)).isoformat()
            within = elapsed <= window

        if order.get("is_external_channel"):
            allowed, reason = None, "외부 채널 주문은 해당 사이트 고객센터에서 확인"
        elif made_to_order:
            allowed, reason = False, result["reason"]
        elif within is None:
            allowed, reason = None, "아직 수령 전이라 기간이 시작되지 않음"
        elif within and result["requires_unopened"]:
            allowed, reason = None, "신청 기간 이내지만 미개봉일 때만 가능. 고객에게 개봉 여부 확인 필요"
        elif within:
            allowed, reason = True, "신청 기간 이내"
        else:
            allowed, reason = False, "신청 기간 초과"

        open_ids = [r["return_id"] for r in self._returns_of(order["order_id"]) if r["stage"] not in DONE_STAGES]
        result.update(
            order_id=order["order_id"],
            is_external_channel=bool(order.get("is_external_channel")),
            days_elapsed=elapsed,
            days_left=days_left,
            deadline=deadline,
            within_window=within,
            return_allowed=allowed,
            reason=reason,
            return_open=bool(open_ids),
            open_return_ids=open_ids,
        )
        if result["return_costs"] is not None:
            result["return_costs"] = self._costs(order)
            opened = [r for r in self._returns_of(order["order_id"]) if r["return_id"] in open_ids]
            if opened:
                result["return_costs"] = open_return_costs(max(opened, key=lambda r: r["requested_at"]), result["return_costs"])
        return result

    def _costs(self, order: dict) -> dict:
        """이 주문의 반품 비용. 상품이 여러 종류면 환불액은 계산하지 않는다."""
        if len(order["items"]) != 1:
            return return_costs()
        item = order["items"][0]
        return return_costs(item["price"] * item["qty"], item["price"], item["qty"])

    def _quantity_costs(self, order: dict) -> list[dict]:
        """수량을 바꿨을 때의 상품 금액, 배송비, 총액, 지금 결제한 금액과의 차이."""
        item, paid = order["items"][0], order["order_amount"] + order["shipping_fee"]
        rows = []
        for n in range(1, item["qty"] + 4):
            if n != item["qty"]:
                fee = self._get_shipping_policy(item["product_id"], None, n, None)["shipping_fee"]
                total = item["price"] * n + fee
                rows.append({"quantity": n, "items": item["price"] * n, "shipping_fee": fee, "total": total,
                             "pay_more": max(total - paid, 0), "refund": max(paid - total, 0)})
        return rows

    def _general_policy(self, product: dict) -> dict:
        """주문과 상관없는 상품의 반품 정책."""
        category = self._category(product)
        blocked = product["made_to_order"] or product.get("return_allowed") is False
        basis, window = category["return_window_basis"], category["return_window_days"]
        reason = f"{basis}로부터 {window}일 이내 접수"
        if blocked:
            reason = product.get("return_blocked_reason", "주문 제작 상품은 교환·반품 불가")
        return {
            "product_id": product["product_id"],
            "name": product["name"],
            "category": category["label"],
            "return_window_days": window,
            "return_window_basis": basis,
            "requires_unopened": category["requires_unopened"],
            "return_allowed": not blocked,
            "reason": reason,
            "defect_exception": None if blocked else DEFECT_RULE + (OPENED_RULE if category["requires_unopened"] else ""),
            "return_costs": None if blocked else return_costs(),
        }
