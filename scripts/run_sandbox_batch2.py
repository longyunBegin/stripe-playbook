#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Stripe Test Mode 第二批自动化沙盒实验（EXP-06 部分退款 / EXP-07 Radar 风控 / EXP-08 EUR & GBP 多币种汇率折算）。
安全护栏：强制校验密钥前缀必须为 sk_test_。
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
ASSETS_DIR = ROOT / "04-沙盒实测与病例库" / "assets"
OUT_JSON = ASSETS_DIR / "sandbox_batch2_results.json"
OUT_CSV_REFUND = ASSETS_DIR / "exp06_partial_refund_txns.csv"
OUT_CSV_FX = ASSETS_DIR / "exp08_fx_multicurrency_txns.csv"


def load_test_key() -> str:
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("STRIPE_SECRET_KEY="):
            key = line.split("=", 1)[1].strip().strip('"').strip("'")
            if not key.startswith("sk_test_"):
                raise RuntimeError("安全拦截：STRIPE_SECRET_KEY 必须以 sk_test_ 开头。")
            return key
    raise RuntimeError(".env 中未找到 STRIPE_SECRET_KEY")


class StripeClient:
    def __init__(self, secret_key: str):
        token = base64.b64encode(f"{secret_key}:".encode("utf-8")).decode("ascii")
        self.auth_header = f"Basic {token}"
        self.api_version_seen = None

    def request(self, method: str, path: str, data=None):
        url = f"https://api.stripe.com/v1{path}"
        headers = {"Authorization": self.auth_header}
        body = None
        if data is not None:
            if method.upper() == "GET":
                url = f"{url}?{urllib.parse.urlencode(data, doseq=True)}"
            else:
                body = urllib.parse.urlencode(data, doseq=True).encode("utf-8")
                headers["Content-Type"] = "application/x-www-form-urlencoded"

        last_err = None
        for attempt in range(4):
            req = urllib.request.Request(url, data=body, headers=headers, method=method.upper())
            try:
                with urllib.request.urlopen(req, timeout=25) as resp:
                    if not self.api_version_seen and resp.headers.get("Stripe-Version"):
                        self.api_version_seen = resp.headers.get("Stripe-Version")
                    return resp.status, json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                if not self.api_version_seen and e.headers.get("Stripe-Version"):
                    self.api_version_seen = e.headers.get("Stripe-Version")
                raw = e.read().decode("utf-8", errors="replace")
                try:
                    return e.code, json.loads(raw)
                except Exception:
                    return e.code, {"raw": raw}
            except Exception as e:
                last_err = e
                time.sleep(0.8 * (attempt + 1))
        raise last_err


def ts_iso(ts):
    if not ts:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def wait_for_bt(client: StripeClient, charge_id: str):
    for _ in range(6):
        _, ch = client.request("GET", f"/charges/{charge_id}", {"expand[]": "balance_transaction"})
        bt = ch.get("balance_transaction")
        if isinstance(bt, dict):
            return ch, bt
        time.sleep(1.2)
    return ch, None


def write_bt_csv(path: Path, txns):
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["id", "type", "source", "settlement_currency", "amount_cents", "fee_cents", "net_cents", "exchange_rate", "status", "created_utc", "available_on_utc"])
        for bt in txns:
            if not isinstance(bt, dict):
                continue
            w.writerow([
                bt["id"],
                bt["type"],
                bt.get("source"),
                bt.get("currency"),
                bt["amount"],
                bt["fee"],
                bt["net"],
                bt.get("exchange_rate"),
                bt.get("status"),
                ts_iso(bt.get("created")),
                ts_iso(bt.get("available_on")),
            ])


def main():
    client = StripeClient(load_test_key())
    results = {
        "run_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "stripe_api_version": None,
        "experiments": {},
    }

    # ---------------------------------------------------------
    # EXP-06: 部分退款（$100 -> 退 $30 -> 再退 $20）的 fee 行为
    # ---------------------------------------------------------
    _, pi6 = client.request("POST", "/payment_intents", {
        "amount": 10000,
        "currency": "usd",
        "payment_method": "pm_card_visa",
        "confirm": "true",
        "automatic_payment_methods[enabled]": "true",
        "automatic_payment_methods[allow_redirects]": "never",
        "metadata[order_id]": "order_exp06_partial_refund",
    })
    ch6_id = pi6["latest_charge"]
    ch6_obj, bt6_charge = wait_for_bt(client, ch6_id)

    _, ref1 = client.request("POST", "/refunds", {
        "charge": ch6_id,
        "amount": 3000,
        "expand[]": "balance_transaction",
    })
    _, ref2 = client.request("POST", "/refunds", {
        "charge": ch6_id,
        "amount": 2000,
        "expand[]": "balance_transaction",
    })
    _, ch6_final = client.request("GET", f"/charges/{ch6_id}")

    bt6_ref1 = ref1.get("balance_transaction")
    bt6_ref2 = ref2.get("balance_transaction")
    write_bt_csv(OUT_CSV_REFUND, [bt6_charge, bt6_ref1, bt6_ref2])

    results["experiments"]["exp06_partial_refund"] = {
        "payment_intent_id": pi6["id"],
        "charge_id": ch6_id,
        "charge_txn": {
            "id": bt6_charge["id"],
            "amount": bt6_charge["amount"],
            "fee": bt6_charge["fee"],
            "net": bt6_charge["net"],
        },
        "refund1_30usd": {
            "id": ref1["id"],
            "txn_id": bt6_ref1["id"],
            "amount": bt6_ref1["amount"],
            "fee": bt6_ref1["fee"],
            "net": bt6_ref1["net"],
        },
        "refund2_20usd": {
            "id": ref2["id"],
            "txn_id": bt6_ref2["id"],
            "amount": bt6_ref2["amount"],
            "fee": bt6_ref2["fee"],
            "net": bt6_ref2["net"],
        },
        "charge_amount_refunded_total": ch6_final.get("amount_refunded"),
        "charge_fully_refunded_flag": ch6_final.get("refunded"),
        "remaining_net_cents": bt6_charge["net"] + bt6_ref1["net"] + bt6_ref2["net"],
        "effective_fee_rate_on_kept_50usd_pct": round((bt6_charge["fee"] / 5000.0) * 100, 2),
    }

    # ---------------------------------------------------------
    # EXP-07: Radar 风控测试卡（elevated vs highest）
    # ---------------------------------------------------------
    st_elev, pi7_elev = client.request("POST", "/payment_intents", {
        "amount": 10000,
        "currency": "usd",
        "payment_method": "pm_card_riskLevelElevated",
        "confirm": "true",
        "automatic_payment_methods[enabled]": "true",
        "automatic_payment_methods[allow_redirects]": "never",
        "expand[]": "latest_charge",
        "metadata[order_id]": "order_exp07_radar_elevated",
    })
    ch7_elev = pi7_elev.get("latest_charge") or {}

    st_high, pi7_high_err = client.request("POST", "/payment_intents", {
        "amount": 10000,
        "currency": "usd",
        "payment_method": "pm_card_riskLevelHighest",
        "confirm": "true",
        "automatic_payment_methods[enabled]": "true",
        "automatic_payment_methods[allow_redirects]": "never",
        "metadata[order_id]": "order_exp07_radar_highest",
    })
    high_ch_id = (pi7_high_err.get("error") or {}).get("charge")
    ch7_high = {}
    if high_ch_id:
        _, ch7_high = client.request("GET", f"/charges/{high_ch_id}")

    results["experiments"]["exp07_radar_risk"] = {
        "elevated_card": {
            "http_status": st_elev,
            "payment_intent_id": pi7_elev.get("id"),
            "pi_status": pi7_elev.get("status"),
            "charge_id": ch7_elev.get("id"),
            "outcome": ch7_elev.get("outcome"),
        },
        "highest_card": {
            "http_status": st_high,
            "error_code": (pi7_high_err.get("error") or {}).get("code"),
            "decline_code": (pi7_high_err.get("error") or {}).get("decline_code"),
            "error_message": (pi7_high_err.get("error") or {}).get("message"),
            "charge_id": high_ch_id,
            "outcome": ch7_high.get("outcome"),
        },
    }

    # ---------------------------------------------------------
    # EXP-08: 非美币种（EUR 法国卡 / GBP 英国卡）汇率折算与跨境费流水
    # ---------------------------------------------------------
    fx_txns = []
    _, pi8_eur = client.request("POST", "/payment_intents", {
        "amount": 10000,
        "currency": "eur",
        "payment_method": "pm_card_fr",
        "confirm": "true",
        "automatic_payment_methods[enabled]": "true",
        "automatic_payment_methods[allow_redirects]": "never",
        "metadata[order_id]": "order_exp08_eur_fr",
    })
    ch8_eur, bt8_eur = wait_for_bt(client, pi8_eur["latest_charge"])
    fx_txns.append(bt8_eur)

    # 对 EUR 交易发起 10 EUR 部分退款，验证退款流水的汇率折算字段
    _, ref_eur = client.request("POST", "/refunds", {
        "charge": pi8_eur["latest_charge"],
        "amount": 1000,
        "expand[]": "balance_transaction",
    })
    bt8_eur_ref = ref_eur.get("balance_transaction")
    fx_txns.append(bt8_eur_ref)

    _, pi8_gbp = client.request("POST", "/payment_intents", {
        "amount": 10000,
        "currency": "gbp",
        "payment_method": "pm_card_gb",
        "confirm": "true",
        "automatic_payment_methods[enabled]": "true",
        "automatic_payment_methods[allow_redirects]": "never",
        "metadata[order_id]": "order_exp08_gbp_uk",
    })
    ch8_gbp, bt8_gbp = wait_for_bt(client, pi8_gbp["latest_charge"])
    fx_txns.append(bt8_gbp)

    write_bt_csv(OUT_CSV_FX, fx_txns)

    results["experiments"]["exp08_fx_multicurrency"] = {
        "eur_charge": {
            "payment_intent_id": pi8_eur["id"],
            "charge_id": pi8_eur["latest_charge"],
            "presentment_currency": "eur",
            "presentment_amount": 10000,
            "card_country": (ch8_eur.get("payment_method_details") or {}).get("card", {}).get("country"),
            "settlement_currency": bt8_eur["currency"],
            "settlement_amount": bt8_eur["amount"],
            "exchange_rate": bt8_eur.get("exchange_rate"),
            "fee": bt8_eur["fee"],
            "net": bt8_eur["net"],
            "effective_fee_pct": round((bt8_eur["fee"] / bt8_eur["amount"]) * 100, 2) if bt8_eur["amount"] else None,
            "fee_details": bt8_eur.get("fee_details", []),
        },
        "eur_partial_refund_10eur": {
            "refund_id": ref_eur["id"],
            "txn_id": bt8_eur_ref["id"],
            "settlement_currency": bt8_eur_ref["currency"],
            "settlement_amount": bt8_eur_ref["amount"],
            "exchange_rate": bt8_eur_ref.get("exchange_rate"),
            "fee": bt8_eur_ref["fee"],
            "net": bt8_eur_ref["net"],
        },
        "gbp_charge": {
            "payment_intent_id": pi8_gbp["id"],
            "charge_id": pi8_gbp["latest_charge"],
            "presentment_currency": "gbp",
            "presentment_amount": 10000,
            "card_country": (ch8_gbp.get("payment_method_details") or {}).get("card", {}).get("country"),
            "settlement_currency": bt8_gbp["currency"],
            "settlement_amount": bt8_gbp["amount"],
            "exchange_rate": bt8_gbp.get("exchange_rate"),
            "fee": bt8_gbp["fee"],
            "net": bt8_gbp["net"],
            "effective_fee_pct": round((bt8_gbp["fee"] / bt8_gbp["amount"]) * 100, 2) if bt8_gbp["amount"] else None,
            "fee_details": bt8_gbp.get("fee_details", []),
        },
    }

    results["stripe_api_version"] = client.api_version_seen
    OUT_JSON.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
