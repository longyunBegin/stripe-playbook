#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
EXP-10：Stripe Test Clocks 订阅深测。
零外部依赖（Python 标准库），强制 sk_test_ 护栏。
链路：试用期 14 天 → 试用结束自动扣首期 → 中途升级 Proration 按秒折算
      → 换失败卡 → 续费失败 → Smart Retries 重试 → 自动停权（canceled/unpaid）。
全程记录 Subscription / Invoice 状态与 Events 时序。
输出：04-沙盒实测与病例库/assets/exp10_testclock_results.json
"""
import base64
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/Applications/longyun/stripe")
ENV_PATH = ROOT / ".env"
OUT_JSON = ROOT / "04-沙盒实测与病例库" / "assets" / "exp10_testclock_results.json"
DAY = 86400


def load_test_key() -> str:
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("STRIPE_SECRET_KEY="):
            key = line.split("=", 1)[1].strip().strip('"').strip("'")
            if not key.startswith("sk_test_"):
                raise RuntimeError("安全拦截：STRIPE_SECRET_KEY 必须以 sk_test_ 开头。")
            return key
    raise RuntimeError(".env 中未找到 STRIPE_SECRET_KEY")


def flatten(obj, prefix=""):
    items = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            items.extend(flatten(v, f"{prefix}[{k}]" if prefix else k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            items.extend(flatten(v, f"{prefix}[{i}]"))
    elif isinstance(obj, bool):
        items.append((prefix, "true" if obj else "false"))
    elif obj is not None:
        items.append((prefix, str(obj)))
    return items


class Client:
    def __init__(self, key):
        self.auth = "Basic " + base64.b64encode((key + ":").encode()).decode()

    def call(self, method, path, params=None):
        url = "https://api.stripe.com" + path
        data = None
        if method == "POST":
            data = urllib.parse.urlencode(flatten(params or {})).encode()
        elif params:
            url += "?" + urllib.parse.urlencode(flatten(params))
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Authorization", self.auth)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode() or "{}")


def ts(epoch):
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def main():
    c = Client(load_test_key())
    R = {"experiment": "EXP-10", "started_at": datetime.now(timezone.utc).isoformat(),
         "timeline": []}
    t_start = int(time.time())

    def log(stage, data):
        R["timeline"].append({"stage": stage, "data": data})
        print(f"[{stage}] {json.dumps(data, ensure_ascii=False)[:300]}")

    def must(status, obj, what):
        if status >= 300:
            raise RuntimeError(f"{what} failed HTTP {status}: {json.dumps(obj)[:400]}")
        return obj

    def advance(clock_id, frozen, label):
        s, clock = c.call("POST", f"/v1/test_helpers/test_clocks/{clock_id}/advance",
                          {"frozen_time": frozen})
        must(s, clock, f"advance {label}")
        for _ in range(60):
            s, clock = c.call("GET", f"/v1/test_helpers/test_clocks/{clock_id}")
            if clock.get("status") == "ready":
                break
            time.sleep(2)
        log(f"clock_advance_{label}", {"frozen_time": frozen, "at": ts(frozen),
                                       "status": clock.get("status")})
        return clock

    def sub_state(sub_id, label):
        s, sub = c.call("GET", f"/v1/subscriptions/{sub_id}")
        must(s, sub, "get subscription")
        item = sub["items"]["data"][0]
        state = {
            "status": sub["status"],
            "current_period_start": ts(item["current_period_start"]),
            "current_period_end": ts(item["current_period_end"]),
            "trial_end": ts(sub["trial_end"]) if sub.get("trial_end") else None,
            "cancel_at": ts(sub["cancel_at"]) if sub.get("cancel_at") else None,
            "canceled_at": ts(sub["canceled_at"]) if sub.get("canceled_at") else None,
            "latest_invoice": sub.get("latest_invoice"),
            "price_amount": item["price"]["unit_amount"],
        }
        log(label, state)
        return sub, state

    def invoice_state(inv_id, label):
        s, inv = c.call("GET", f"/v1/invoices/{inv_id}")
        must(s, inv, "get invoice")
        lines = [{
            "description": ln.get("description"), "amount": ln["amount"],
            "proration": ln.get("proration"),
            "period_start": ts(ln["period"]["start"]),
            "period_end": ts(ln["period"]["end"]),
        } for ln in inv["lines"]["data"]]
        state = {
            "id": inv["id"], "number": inv.get("number"), "status": inv["status"],
            "amount_due": inv["amount_due"], "amount_paid": inv["amount_paid"],
            "attempt_count": inv["attempt_count"],
            "next_payment_attempt": ts(inv["next_payment_attempt"])
            if inv.get("next_payment_attempt") else None,
            "billing_reason": inv.get("billing_reason"),
            "lines": lines,
        }
        log(label, state)
        return inv, state

    # ---------- 1. 建时钟 + 客户 + 价格 ----------
    t0 = t_start
    s, clock = c.call("POST", "/v1/test_helpers/test_clocks",
                      {"frozen_time": t0, "name": "EXP-10 subscription clock"})
    clock = must(s, clock, "create clock")
    clock_id = clock["id"]
    log("clock_created", {"id": clock_id, "frozen_time": ts(t0)})

    s, cust = c.call("POST", "/v1/customers", {
        "name": "EXP10 演示客户", "email": "exp10@example.com",
        "test_clock": clock_id, "metadata": {"exp": "EXP-10"}})
    cust = must(s, cust, "create customer")

    def attach_card(token, label):
        s, pm = c.call("POST", f"/v1/payment_methods/{token}/attach",
                       {"customer": cust["id"]})
        pm = must(s, pm, f"attach pm {label}")
        s, _ = c.call("POST", f"/v1/customers/{cust['id']}",
                      {"invoice_settings": {"default_payment_method": pm["id"]}})
        must(s, _, "set default pm")
        log(f"card_attached_{label}", {"pm": pm["id"], "last4": pm["card"]["last4"]})
        return pm["id"]

    attach_card("pm_card_visa", "good_4242")

    s, prod = c.call("POST", "/v1/products",
                     {"name": "EXP10 订阅演示", "metadata": {"exp": "EXP-10"}})
    prod = must(s, prod, "create product")
    prices = {}
    for tag, amount in (("basic", 1900), ("pro", 4900)):
        s, price = c.call("POST", "/v1/prices", {
            "product": prod["id"], "currency": "usd", "unit_amount": amount,
            "recurring": {"interval": "month"}, "nickname": f"EXP10 {tag}"})
        prices[tag] = must(s, price, f"create price {tag}")["id"]
    log("prices", prices)

    # ---------- 2. 试用订阅 ----------
    s, sub = c.call("POST", "/v1/subscriptions", {
        "customer": cust["id"],
        "items": [{"price": prices["basic"]}],
        "trial_period_days": 14,
        "metadata": {"exp": "EXP-10"}})
    sub = must(s, sub, "create subscription")
    sub_id = sub["id"]
    sub_state(sub_id, "sub_trialing")
    invoice_state(sub["latest_invoice"], "invoice_trial")

    # ---------- 3. 试用结束 → 首期扣款 ----------
    advance(clock_id, t0 + 15 * DAY, "trial_end_plus_1d")
    sub, _ = sub_state(sub_id, "sub_after_trial")
    invoice_state(sub["latest_invoice"], "invoice_first_paid")

    # ---------- 4. 中途升级 Proration ----------
    advance(clock_id, t0 + 25 * DAY, "mid_cycle_day10_of_period")
    s, sub_now = c.call("GET", f"/v1/subscriptions/{sub_id}")
    item_id = sub_now["items"]["data"][0]["id"]
    s, sub_up = c.call("POST", f"/v1/subscriptions/{sub_id}", {
        "items": [{"id": item_id, "price": prices["pro"]}],
        "proration_behavior": "always_invoice"})
    sub_up = must(s, sub_up, "upgrade subscription")
    log("upgrade_done", {"status": sub_up["status"],
                         "latest_invoice": sub_up.get("latest_invoice")})
    invoice_state(sub_up["latest_invoice"], "invoice_proration")
    sub_state(sub_id, "sub_after_upgrade")

    # ---------- 5. 换失败卡 → 续费失败 + Smart Retries ----------
    attach_card("pm_card_chargeCustomerFail", "failing_0341")
    # 当前周期结束约在 t0+14+30=44 天；推进到续费后 1 天
    advance(clock_id, t0 + 46 * DAY, "renewal_fail_day")
    sub, _ = sub_state(sub_id, "sub_renewal_failed")
    invoice_state(sub["latest_invoice"], "invoice_renewal_failed")

    # 分步推进，观察重试与停权
    for extra_days in (3, 7, 14, 21, 35, 60):
        advance(clock_id, t0 + (46 + extra_days) * DAY, f"retry_window_plus_{extra_days}d")
        sub, state = sub_state(sub_id, f"sub_retry_plus_{extra_days}d")
        invoice_state(sub["latest_invoice"], f"invoice_retry_plus_{extra_days}d")
        if state["status"] in ("canceled", "unpaid", "incomplete_expired"):
            log("terminal_status_reached", {"status": state["status"],
                                            "at_simulated": ts(t0 + (46 + extra_days) * DAY)})
            break

    # ---------- 6. Events 时序 ----------
    events, starting_after = [], None
    for _ in range(5):
        params = {"limit": 100, "created": {"gte": t_start - 60}}
        if starting_after:
            params["starting_after"] = starting_after
        s, lst = c.call("GET", "/v1/events", params)
        if s >= 300:
            break
        data = lst.get("data", [])
        events.extend(data)
        if not lst.get("has_more") or not data:
            break
        starting_after = data[-1]["id"]
    mine = []
    for ev in events:
        obj = ev.get("data", {}).get("object", {})
        blob = json.dumps(obj)
        if cust["id"] in blob or sub_id in blob:
            mine.append({"created": ts(ev["created"]), "type": ev["type"],
                         "object_id": obj.get("id")})
    mine.sort(key=lambda x: x["created"])
    R["events_timeline"] = mine
    print(f"events captured: {len(mine)}")
    for e in mine:
        print(" ", e["created"], e["type"], e["object_id"])

    # ---------- 7. 清理时钟 ----------
    s, deleted = c.call("DELETE", f"/v1/test_helpers/test_clocks/{clock_id}")
    log("clock_deleted", {"http_status": s, "deleted": deleted.get("deleted")})

    R["finished_at"] = datetime.now(timezone.utc).isoformat()
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(R, ensure_ascii=False, indent=2), encoding="utf-8")
    print("written:", OUT_JSON)


if __name__ == "__main__":
    main()
