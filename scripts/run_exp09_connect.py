#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
EXP-09：Connect Destination Charges vs Separate Charges & Transfers 实测。
零外部依赖（Python 标准库），强制 sk_test_ 护栏。
验证项：
  A. Destination Charge（application_fee + transfer_data + on_behalf_of）的
     Transfer / Application Fee / 双方 BalanceTransaction 流水
  B. Separate Charges & Transfers（transfer_group + 1 对多 Transfer）流水，
     确认无 Application Fee 对象、平台留存差额
  C. 两模式下拒付（0259 卡）扣款归属：扣平台还是扣子商户
  D. Transfer Reversal 追回路径
输出：04-沙盒实测与病例库/assets/exp09_connect_results.json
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
OUT_JSON = ROOT / "04-沙盒实测与病例库" / "assets" / "exp09_connect_results.json"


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
            key = f"{prefix}[{k}]" if prefix else k
            items.extend(flatten(v, key))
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
        self.key = key
        token = base64.b64encode((key + ":").encode()).decode()
        self.auth = f"Basic {token}"

    def _send(self, req, data):
        last = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, data=data, timeout=60) as r:
                    return r.status, json.loads(r.read().decode())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read().decode() or "{}")
            except (urllib.error.URLError, TimeoutError) as e:
                last = e
                time.sleep(2 * (attempt + 1))
        raise last

    def call(self, method, path, params=None, stripe_account=None):
        url = "https://api.stripe.com" + path
        data = None
        if method == "POST":
            data = urllib.parse.urlencode(flatten(params or {})).encode()
        elif params:
            url += "?" + urllib.parse.urlencode(flatten(params))
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Authorization", self.auth)
        if stripe_account:
            req.add_header("Stripe-Account", stripe_account)
        return self._send(req, data)

    def call_json(self, method, path, body=None):
        """Accounts v2 JSON API（新 Connect 集成强制 v2，v1 建户被拒）。"""
        req = urllib.request.Request("https://api.stripe.com" + path, method=method)
        req.add_header("Authorization", "Bearer " + self.key)
        req.add_header("Stripe-Version", "2026-12-16.endive")
        req.add_header("Content-Type", "application/json")
        data = json.dumps(body).encode() if body is not None else None
        return self._send(req, data)


def slim_txn(t):
    return {k: t.get(k) for k in
            ("id", "type", "amount", "fee", "net", "currency", "status",
             "available_on", "source", "description", "reporting_category")}


def main():
    c = Client(load_test_key())
    R = {"experiment": "EXP-09", "started_at": datetime.now(timezone.utc).isoformat(),
         "steps": {}}
    t0 = int(time.time()) - 5

    def record(name, status, obj):
        R["steps"][name] = {"http_status": status, "result": obj}
        ok = status < 300
        print(f"[{'OK' if ok else 'ERR'}] {name}: HTTP {status}")
        if not ok:
            print("   ", json.dumps(obj.get("error", obj), ensure_ascii=False)[:400])
        return ok

    # ---------- 1. 创建两个 Custom 子商户 ----------
    def create_seller(tag, name, email):
        # Accounts v2：dashboard=none（原 Custom 等价物），
        # fees_collector / losses_collector = application（平台承担费用与损失）
        s, acct = c.call_json("POST", "/v2/core/accounts", {
            "display_name": name, "contact_email": email,
            "identity": {"country": "US", "entity_type": "individual"},
            "dashboard": "none",
            "defaults": {"responsibilities": {"fees_collector": "application",
                                              "losses_collector": "application"}},
            "configuration": {
                "merchant": {"capabilities": {"card_payments": {"requested": True}}},
                "recipient": {"capabilities": {"stripe_balance": {
                    "stripe_transfers": {"requested": True}}}},
            },
            "metadata": {"exp": "EXP-09", "tag": tag},
        })
        if not record(f"create_seller_{tag}", s,
                      acct if s >= 300 else {"id": acct["id"]}):
            return None
        acct_id = acct["id"]
        s, _ = c.call_json("POST", f"/v2/core/accounts/{acct_id}", {
            "defaults": {"profile": {
                "product_description": "演示课程与服务撮合（沙盒测试）",
                "business_url": "https://longyunbegin.github.io/stripe-playbook/",
                "doing_business_as": name}},
            "identity": {
                "individual": {
                    "given_name": "Test", "surname": name, "email": email,
                    "phone": "+14155552671",
                    "date_of_birth": {"day": 1, "month": 1, "year": 1901},
                    "address": {"line1": "address_full_match", "city": "New York",
                                "state": "NY", "postal_code": "10001", "country": "US"},
                    "id_numbers": [{"type": "us_ssn", "value": "000000000"}],
                },
                "attestations": {"terms_of_service": {"account": {
                    "date": "2026-12-25T05:40:00Z", "ip": "127.0.0.1"}}},
            },
            "configuration": {"merchant": {
                "mcc": "5734",
                "statement_descriptor": {"descriptor": f"{name.upper()} DEMO",
                                         "prefix": name.upper()},
                "support": {"url": "https://longyunbegin.github.io/stripe-playbook/",
                            "email": email, "phone": "+14155552671"},
            }},
        })
        record(f"onboard_seller_{tag}", s, _ if s >= 300 else {"id": acct_id})
        s, ext = c.call("POST", f"/v1/accounts/{acct_id}/external_accounts", {
            "external_account": {
                "object": "bank_account", "country": "US", "currency": "usd",
                "routing_number": "110000000", "account_number": "000123456789",
                "account_holder_name": name, "account_holder_type": "individual",
            }})
        record(f"external_account_{tag}", s, ext if s >= 300 else
               {"id": ext["id"], "bank_name": ext.get("bank_name")})
        # 轮询能力状态（stripe_transfers active 才能收 Transfer）
        caps = {}
        for _ in range(15):
            inc = ["configuration.merchant", "configuration.recipient", "requirements"]
            q = urllib.parse.urlencode([(f"include[{i}]", v)
                                        for i, v in enumerate(inc)])
            s, full = c.call_json("GET", f"/v2/core/accounts/{acct_id}?{q}")
            cfg = full.get("configuration") or {}
            caps = {
                "card_payments": (((cfg.get("merchant") or {}).get("capabilities") or {})
                                  .get("card_payments") or {}).get("status"),
                "stripe_transfers": ((((cfg.get("recipient") or {}).get("capabilities") or {})
                                      .get("stripe_balance") or {})
                                     .get("stripe_transfers") or {}).get("status"),
                "requirements": [e.get("description") for e in
                                 (full.get("requirements") or {}).get("entries", [])],
            }
            if caps["stripe_transfers"] == "active":
                break
            time.sleep(2)
        R["steps"][f"create_seller_{tag}"]["capabilities"] = caps
        print(f"   seller {tag} caps: {caps}")
        return acct_id

    seller_a = create_seller("A", "SellerA", "seller-a@example.com")
    seller_b = create_seller("B", "SellerB", "seller-b@example.com")
    if not seller_a or not seller_b:
        OUT_JSON.write_text(json.dumps(R, ensure_ascii=False, indent=2), encoding="utf-8")
        print("子商户创建失败，已保存错误详情到", OUT_JSON)
        return

    def pay_intent(amount, pm_token, extra):
        params = {
            "amount": amount, "currency": "usd", "confirm": True,
            "payment_method": pm_token,
            "automatic_payment_methods": {"enabled": True, "allow_redirects": "never"},
        }
        params.update(extra)
        return c.call("POST", "/v1/payment_intents", params)

    def charge_of(pi):
        s, ch = c.call("GET", f"/v1/charges/{pi['latest_charge']}")
        return ch

    def balance_txns(account=None):
        s, lst = c.call("GET", "/v1/balance_transactions",
                        {"limit": 100, "created": {"gte": t0}}, stripe_account=account)
        return [slim_txn(t) for t in lst.get("data", [])] if s < 300 else lst

    # ---------- 2. Destination Charge：$100，抽佣 $10，on_behalf_of A ----------
    s, pi = pay_intent(10000, "pm_card_visa", {
        "application_fee_amount": 1000,
        "transfer_data": {"destination": seller_a},
        "description": "EXP-09 destination charge",
        "metadata": {"exp": "EXP-09", "mode": "destination"},
    })
    if record("destination_charge", s, pi if s >= 300 else
              {"id": pi["id"], "status": pi["status"], "amount": pi["amount"]}):
        ch = charge_of(pi)
        R["steps"]["destination_charge"]["charge"] = {
            k: ch.get(k) for k in ("id", "amount", "application_fee_amount",
                                   "transfer", "on_behalf_of", "balance_transaction",
                                   "status", "disputed")}
        if ch.get("transfer"):
            s2, tr = c.call("GET", f"/v1/transfers/{ch['transfer']}")
            R["steps"]["destination_charge"]["transfer"] = {
                k: tr.get(k) for k in ("id", "amount", "currency", "destination",
                                       "destination_payment", "source_transaction",
                                       "reversed", "amount_reversed")}
        if ch.get("application_fee"):
            s3, fee = c.call("GET", f"/v1/application_fees/{ch['application_fee']}")
            R["steps"]["destination_charge"]["application_fee"] = {
                k: fee.get(k) for k in ("id", "amount", "currency", "account",
                                        "charge", "refunded", "amount_refunded")}
        R["steps"]["destination_charge"]["platform_txns"] = balance_txns()
        R["steps"]["destination_charge"]["seller_a_txns"] = balance_txns(seller_a)
        dest_transfer_id = ch.get("transfer")

    # ---------- 2b. on_behalf_of 变体（子商户 card_payments 未激活时） ----------
    s, pi = pay_intent(10000, "pm_card_visa", {
        "application_fee_amount": 1000,
        "transfer_data": {"destination": seller_a},
        "on_behalf_of": seller_a,
        "description": "EXP-09 destination on_behalf_of attempt",
        "metadata": {"exp": "EXP-09", "mode": "destination_on_behalf_of"},
    })
    record("destination_on_behalf_of_attempt", s,
           pi if s >= 300 else {"id": pi["id"], "status": pi["status"]})

    # ---------- 3. Separate Charges & Transfers：$100 → A $60 + B $30 ----------
    s, pi = pay_intent(10000, "pm_card_visa", {
        "transfer_group": "exp09_sep_order_001",
        "description": "EXP-09 separate charge",
        "metadata": {"exp": "EXP-09", "mode": "separate"},
    })
    if record("separate_charge", s, pi if s >= 300 else
              {"id": pi["id"], "status": pi["status"], "amount": pi["amount"]}):
        ch = charge_of(pi)
        R["steps"]["separate_charge"]["charge"] = {
            k: ch.get(k) for k in ("id", "amount", "application_fee_amount",
                                   "transfer", "transfer_group", "balance_transaction")}
        for tag, dest, amt in (("A", seller_a, 6000), ("B", seller_b, 3000)):
            s2, tr = c.call("POST", "/v1/transfers", {
                "amount": amt, "currency": "usd", "destination": dest,
                "transfer_group": "exp09_sep_order_001",
                "source_transaction": ch["id"],
                "description": f"EXP-09 separate transfer to {tag}",
            })
            record(f"separate_transfer_{tag}", s2, tr if s2 >= 300 else {
                k: tr.get(k) for k in ("id", "amount", "destination",
                                       "destination_payment", "source_transaction",
                                       "transfer_group")})
        R["steps"]["separate_charge"]["platform_txns"] = balance_txns()
        R["steps"]["separate_charge"]["seller_a_txns"] = balance_txns(seller_a)
        R["steps"]["separate_charge"]["seller_b_txns"] = balance_txns(seller_b)

    # ---------- 4. Destination 拒付归属（0259 卡） ----------
    s, pi = pay_intent(10000, "pm_card_createDispute", {
        "application_fee_amount": 1000,
        "transfer_data": {"destination": seller_a},
        "description": "EXP-09 destination dispute",
        "metadata": {"exp": "EXP-09", "mode": "destination_dispute"},
    })
    if record("destination_dispute_charge", s, pi if s >= 300 else
              {"id": pi["id"], "status": pi["status"]}):
        time.sleep(3)
        ch = charge_of(pi)
        R["steps"]["destination_dispute_charge"]["charge"] = {
            k: ch.get(k) for k in ("id", "amount", "disputed", "transfer",
                                   "application_fee_amount", "on_behalf_of")}
        s2, dps = c.call("GET", "/v1/disputes", {"charge": ch["id"]})
        R["steps"]["destination_dispute_charge"]["disputes"] = [
            {k: d.get(k) for k in ("id", "amount", "currency", "reason", "status",
                                   "charge", "balance_transactions")}
            for d in dps.get("data", [])]
        R["steps"]["destination_dispute_charge"]["platform_txns"] = balance_txns()
        R["steps"]["destination_dispute_charge"]["seller_a_txns"] = balance_txns(seller_a)

    # ---------- 5. Separate 拒付归属 ----------
    s, pi = pay_intent(10000, "pm_card_createDispute", {
        "transfer_group": "exp09_sep_order_002",
        "description": "EXP-09 separate dispute",
        "metadata": {"exp": "EXP-09", "mode": "separate_dispute"},
    })
    if record("separate_dispute_charge", s, pi if s >= 300 else
              {"id": pi["id"], "status": pi["status"]}):
        time.sleep(3)
        ch = charge_of(pi)
        R["steps"]["separate_dispute_charge"]["charge"] = {
            k: ch.get(k) for k in ("id", "amount", "disputed", "transfer_group")}
        s2, tr = c.call("POST", "/v1/transfers", {
            "amount": 9000, "currency": "usd", "destination": seller_a,
            "transfer_group": "exp09_sep_order_002",
            "source_transaction": ch["id"],
            "description": "EXP-09 separate transfer after dispute",
        })
        record("separate_transfer_after_dispute", s2, tr if s2 >= 300 else {
            k: tr.get(k) for k in ("id", "amount", "destination")})
        s3, dps = c.call("GET", "/v1/disputes", {"charge": ch["id"]})
        R["steps"]["separate_dispute_charge"]["disputes"] = [
            {k: d.get(k) for k in ("id", "amount", "reason", "status", "charge")}
            for d in dps.get("data", [])]
        R["steps"]["separate_dispute_charge"]["platform_txns"] = balance_txns()
        R["steps"]["separate_dispute_charge"]["seller_a_txns"] = balance_txns(seller_a)

    # ---------- 6. Transfer Reversal 追回（第 2 步的 destination transfer） ----------
    if 'dest_transfer_id' in dir() and dest_transfer_id:
        s, rev = c.call("POST", f"/v1/transfers/{dest_transfer_id}/reversals",
                        {"amount": 9000, "description": "EXP-09 clawback test"})
        record("transfer_reversal", s, rev if s >= 300 else {
            k: rev.get(k) for k in ("id", "amount", "currency", "transfer",
                                    "balance_transaction")})
        R["steps"]["transfer_reversal"]["platform_txns"] = balance_txns()
        R["steps"]["transfer_reversal"]["seller_a_txns"] = balance_txns(seller_a)

    # ---------- 7. 期末余额 ----------
    for tag, acct in (("platform", None), ("seller_a", seller_a), ("seller_b", seller_b)):
        s, bal = c.call("GET", "/v1/balance", stripe_account=acct)
        R["steps"][f"final_balance_{tag}"] = {
            "available": bal.get("available"), "pending": bal.get("pending")}
        print(tag, "available:", bal.get("available"), "pending:", bal.get("pending"))

    R["finished_at"] = datetime.now(timezone.utc).isoformat()
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(R, ensure_ascii=False, indent=2), encoding="utf-8")
    print("written:", OUT_JSON)


if __name__ == "__main__":
    main()
