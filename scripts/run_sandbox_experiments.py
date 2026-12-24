#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Stripe Test Mode 自动化沙盒实验脚本（零外部依赖，仅用 Python 标准库）。
安全护栏：强制校验密钥前缀必须为 sk_test_，拒绝执行任何生产密钥。
"""

import base64
import csv
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path("/Applications/longyun/stripe")
ENV_PATH = ROOT / ".env"
OUT_JSON = ROOT / "04-沙盒实测与病例库" / "assets" / "sandbox_raw_results.json"
OUT_CSV = ROOT / "04-沙盒实测与病例库" / "assets" / "exp03_balance_transactions.csv"


def load_test_key() -> str:
    if not ENV_PATH.exists():
        raise RuntimeError(f"未找到 {ENV_PATH}")
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("STRIPE_SECRET_KEY="):
            key = line.split("=", 1)[1].strip().strip('"').strip("'")
            if not key.startswith("sk_test_"):
                raise RuntimeError("安全拦截：STRIPE_SECRET_KEY 必须以 sk_test_ 开头，严禁使用生产密钥。")
            return key
    raise RuntimeError(".env 中未找到 STRIPE_SECRET_KEY")


class StripeClient:
    def __init__(self, secret_key: str):
        token = base64.b64encode(f"{secret_key}:".encode("utf-8")).decode("ascii")
        self.auth_header = f"Basic {token}"
        self.api_version_seen = None

    def request(self, method: str, path: str, data=None, idempotency_key=None):
        url = f"https://api.stripe.com/v1{path}"
        headers = {
            "Authorization": self.auth_header,
        }
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key

        body = None
        if data is not None:
            if method.upper() == "GET":
                qs = urllib.parse.urlencode(data, doseq=True)
                url = f"{url}?{qs}"
            else:
                body = urllib.parse.urlencode(data, doseq=True).encode("utf-8")
                headers["Content-Type"] = "application/x-www-form-urlencoded"

        last_err = None
        for attempt in range(4):
            req = urllib.request.Request(url, data=body, headers=headers, method=method.upper())
            t0 = time.time()
            try:
                with urllib.request.urlopen(req, timeout=25) as resp:
                    ms = int((time.time() - t0) * 1000)
                    if not self.api_version_seen and resp.headers.get("Stripe-Version"):
                        self.api_version_seen = resp.headers.get("Stripe-Version")
                    payload = json.loads(resp.read().decode("utf-8"))
                    return resp.status, payload, ms, resp.headers.get("Request-Id", "")
            except urllib.error.HTTPError as e:
                ms = int((time.time() - t0) * 1000)
                if not self.api_version_seen and e.headers.get("Stripe-Version"):
                    self.api_version_seen = e.headers.get("Stripe-Version")
                raw = e.read().decode("utf-8", errors="replace")
                try:
                    payload = json.loads(raw)
                except Exception:
                    payload = {"raw": raw}
                return e.code, payload, ms, e.headers.get("Request-Id", "")
            except Exception as e:
                last_err = e
                time.sleep(0.8 * (attempt + 1))
        raise last_err


def ts_iso(ts):
    if not ts:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def main():
    key = load_test_key()
    client = StripeClient(key)
    results = {
        "run_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "stripe_api_version": None,
        "experiments": {},
    }
    collected_txns = []

    # ---------------------------------------------------------
    # EXP-01: 失败重试多 Charge + 3DS requires_action
    # ---------------------------------------------------------
    st, pi1, ms1, _ = client.request("POST", "/payment_intents", {
        "amount": 10000,
        "currency": "usd",
        "automatic_payment_methods[enabled]": "true",
        "automatic_payment_methods[allow_redirects]": "never",
        "metadata[order_id]": "order_exp01_retry_demo",
    })
    pi1_id = pi1["id"]

    # 第1次刷余额不足测试卡
    st_fail, fail_resp, ms_fail, _ = client.request("POST", f"/payment_intents/{pi1_id}/confirm", {
        "payment_method": "pm_card_chargeDeclinedInsufficientFunds",
    })
    _, pi1_after_fail, _, _ = client.request("GET", f"/payment_intents/{pi1_id}")

    # 第2次在同一 PaymentIntent 上换正常 Visa 卡重试
    st_ok, pi1_ok, ms_ok, _ = client.request("POST", f"/payment_intents/{pi1_id}/confirm", {
        "payment_method": "pm_card_visa",
    })
    _, pi1_charges, _, _ = client.request("GET", "/charges", {"payment_intent": pi1_id})

    # 3DS 必触发测试卡
    _, pi_3ds, _, _ = client.request("POST", "/payment_intents", {
        "amount": 10000,
        "currency": "usd",
        "payment_method": "pm_card_authenticationRequired",
        "confirm": "true",
        "return_url": "https://example.com/return",
        "automatic_payment_methods[enabled]": "true",
        "metadata[order_id]": "order_exp01_3ds_demo",
    })

    results["experiments"]["exp01_retry_and_3ds"] = {
        "payment_intent_id": pi1_id,
        "attempt1_http_status": st_fail,
        "attempt1_decline_code": fail_resp.get("error", {}).get("decline_code"),
        "attempt1_error_code": fail_resp.get("error", {}).get("code"),
        "status_after_attempt1": pi1_after_fail.get("status"),
        "attempt2_http_status": st_ok,
        "status_after_attempt2": pi1_ok.get("status"),
        "latest_charge_id": pi1_ok.get("latest_charge"),
        "charges_under_same_pi": [
            {
                "id": c["id"],
                "status": c["status"],
                "paid": c["paid"],
                "failure_code": c.get("failure_code"),
                "brand": c.get("payment_method_details", {}).get("card", {}).get("brand"),
                "last4": c.get("payment_method_details", {}).get("card", {}).get("last4"),
                "balance_transaction": c.get("balance_transaction"),
            }
            for c in pi1_charges.get("data", [])
        ],
        "3ds_payment_intent_id": pi_3ds.get("id"),
        "3ds_status": pi_3ds.get("status"),
        "3ds_next_action_type": (pi_3ds.get("next_action") or {}).get("type"),
    }

    # ---------------------------------------------------------
    # EXP-02: 手动预授权 requires_capture -> 部分请款 80 USD -> 二次请款报错
    # ---------------------------------------------------------
    _, pi2, _, _ = client.request("POST", "/payment_intents", {
        "amount": 10000,
        "currency": "usd",
        "capture_method": "manual",
        "payment_method": "pm_card_visa",
        "confirm": "true",
        "automatic_payment_methods[enabled]": "true",
        "automatic_payment_methods[allow_redirects]": "never",
        "expand[]": "latest_charge",
        "metadata[order_id]": "order_exp02_manual_capture",
    })
    pi2_id = pi2["id"]
    ch2 = pi2.get("latest_charge") or {}
    capture_before_ts = (ch2.get("payment_method_details") or {}).get("card", {}).get("capture_before")

    # 部分请款 80 USD
    st_cap1, pi2_cap1, _, _ = client.request("POST", f"/payment_intents/{pi2_id}/capture", {
        "amount_to_capture": 8000,
    })
    # 故意发起第二次请款
    st_cap2, pi2_cap2_err, _, _ = client.request("POST", f"/payment_intents/{pi2_id}/capture", {
        "amount_to_capture": 2000,
    })

    results["experiments"]["exp02_manual_partial_capture"] = {
        "payment_intent_id": pi2_id,
        "charge_id": ch2.get("id"),
        "status_after_auth": pi2.get("status"),
        "amount_capturable_after_auth": pi2.get("amount_capturable"),
        "created_utc": ts_iso(pi2.get("created")),
        "capture_before_ts": capture_before_ts,
        "capture_before_utc": ts_iso(capture_before_ts),
        "partial_capture_http_status": st_cap1,
        "status_after_partial_capture": pi2_cap1.get("status"),
        "amount_received": pi2_cap1.get("amount_received"),
        "amount_capturable_after_partial": pi2_cap1.get("amount_capturable"),
        "second_capture_http_status": st_cap2,
        "second_capture_error_code": pi2_cap2_err.get("error", {}).get("code"),
        "second_capture_error_message": pi2_cap2_err.get("error", {}).get("message"),
    }

    # ---------------------------------------------------------
    # EXP-03: 退款不退手续费 + BalanceTransaction 真实流水与 CSV
    # ---------------------------------------------------------
    ok_charge_id = pi1_ok["latest_charge"]
    _, ok_charge_obj, _, _ = client.request("GET", f"/charges/{ok_charge_id}", {"expand[]": "balance_transaction"})
    charge_txn = ok_charge_obj["balance_transaction"]
    collected_txns.append(charge_txn)

    _, refund_obj, _, _ = client.request("POST", "/refunds", {
        "charge": ok_charge_id,
        "expand[]": "balance_transaction",
    })
    refund_txn = refund_obj["balance_transaction"]
    collected_txns.append(refund_txn)

    # 也把 EXP-02 的 80 USD 部分请款流水收集进 CSV
    _, ch2_after, _, _ = client.request("GET", f"/charges/{ch2['id']}", {"expand[]": "balance_transaction"})
    if isinstance(ch2_after.get("balance_transaction"), dict):
        collected_txns.append(ch2_after["balance_transaction"])

    results["experiments"]["exp03_refund_fee_reconciliation"] = {
        "charge_id": ok_charge_id,
        "charge_txn": {
            "id": charge_txn["id"],
            "type": charge_txn["type"],
            "amount": charge_txn["amount"],
            "fee": charge_txn["fee"],
            "net": charge_txn["net"],
            "status": charge_txn["status"],
            "created_utc": ts_iso(charge_txn["created"]),
            "available_on_utc": ts_iso(charge_txn["available_on"]),
            "fee_details": charge_txn.get("fee_details", []),
        },
        "refund_id": refund_obj["id"],
        "refund_txn": {
            "id": refund_txn["id"],
            "type": refund_txn["type"],
            "amount": refund_txn["amount"],
            "fee": refund_txn["fee"],
            "net": refund_txn["net"],
            "status": refund_txn["status"],
            "created_utc": ts_iso(refund_txn["created"]),
            "available_on_utc": ts_iso(refund_txn["available_on"]),
        },
        "net_sum_after_full_refund_cents": charge_txn["net"] + refund_txn["net"],
    }

    # ---------------------------------------------------------
    # EXP-04: 拒付测试卡触发 Dispute + 余额扣款实测
    # ---------------------------------------------------------
    _, pi4, _, _ = client.request("POST", "/payment_intents", {
        "amount": 10000,
        "currency": "usd",
        "payment_method": "pm_card_createDispute",
        "confirm": "true",
        "automatic_payment_methods[enabled]": "true",
        "automatic_payment_methods[allow_redirects]": "never",
        "metadata[order_id]": "order_exp04_dispute_demo",
    })
    ch4_id = pi4.get("latest_charge")
    dispute_obj = None
    for _ in range(8):
        time.sleep(1.5)
        _, dp_list, _, _ = client.request("GET", "/disputes", {"charge": ch4_id})
        if dp_list.get("data"):
            dispute_obj = dp_list["data"][0]
            break

    dp_txns = []
    if dispute_obj:
        for bt in dispute_obj.get("balance_transactions", []):
            dp_txns.append({
                "id": bt["id"],
                "type": bt["type"],
                "amount": bt["amount"],
                "fee": bt["fee"],
                "net": bt["net"],
                "status": bt["status"],
                "description": bt.get("description"),
            })
            collected_txns.append(bt)

    results["experiments"]["exp04_dispute_withdrawal"] = {
        "payment_intent_id": pi4.get("id"),
        "charge_id": ch4_id,
        "dispute_found": dispute_obj is not None,
        "dispute_id": dispute_obj.get("id") if dispute_obj else None,
        "dispute_status": dispute_obj.get("status") if dispute_obj else None,
        "dispute_reason": dispute_obj.get("reason") if dispute_obj else None,
        "dispute_amount": dispute_obj.get("amount") if dispute_obj else None,
        "evidence_due_by_utc": ts_iso((dispute_obj.get("evidence_details") or {}).get("due_by")) if dispute_obj else None,
        "dispute_balance_transactions": dp_txns,
    }

    # ---------------------------------------------------------
    # EXP-05: Idempotency-Key 同参重放 vs 篡改参数拦截
    # ---------------------------------------------------------
    ikey = f"exp05-idemp-{int(time.time())}"
    st_i1, pi5_1, _, req1 = client.request("POST", "/payment_intents", {
        "amount": 5000,
        "currency": "usd",
        "metadata[order_id]": "order_exp05_idemp",
    }, idempotency_key=ikey)

    st_i2, pi5_2, _, req2 = client.request("POST", "/payment_intents", {
        "amount": 5000,
        "currency": "usd",
        "metadata[order_id]": "order_exp05_idemp",
    }, idempotency_key=ikey)

    st_i3, pi5_3_err, _, req3 = client.request("POST", "/payment_intents", {
        "amount": 6000,
        "currency": "usd",
        "metadata[order_id]": "order_exp05_idemp",
    }, idempotency_key=ikey)

    results["experiments"]["exp05_idempotency"] = {
        "idempotency_key": ikey,
        "call1_http": st_i1,
        "call1_pi_id": pi5_1.get("id"),
        "call2_same_params_http": st_i2,
        "call2_same_params_pi_id": pi5_2.get("id"),
        "same_pi_returned": pi5_1.get("id") == pi5_2.get("id"),
        "call3_tampered_amount_http": st_i3,
        "call3_error_type": pi5_3_err.get("error", {}).get("type"),
        "call3_error_message": pi5_3_err.get("error", {}).get("message"),
    }

    results["stripe_api_version"] = client.api_version_seen

    # 保存原始 JSON 与对账 CSV
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    with OUT_CSV.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "type", "source", "currency", "amount_cents", "fee_cents", "net_cents", "status", "created_utc", "available_on_utc"])
        seen = set()
        for bt in collected_txns:
            if not isinstance(bt, dict) or bt["id"] in seen:
                continue
            seen.add(bt["id"])
            writer.writerow([
                bt["id"],
                bt["type"],
                bt.get("source"),
                bt.get("currency"),
                bt["amount"],
                bt["fee"],
                bt["net"],
                bt.get("status"),
                ts_iso(bt.get("created")),
                ts_iso(bt.get("available_on")),
            ])

    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
