# 实测卡编号：EXP-01 · 同一 PaymentIntent 失败重试多 Charge 与 3DS 中断实测

> **实测时间**：`2026-12-24 08:00:52 UTC`  
> **测试环境**：Stripe Test Mode（脱敏虚拟单）  
> **API 版本**：`2026-12-16.endive`  
> **关联主干章节**：[第 1 章：交易入口与完整交互](../01-主干专栏/01-交易入口与完整交互.md)

## 1. 验证问题
1. 第一次刷卡余额不足失败后，`PaymentIntent` 是否退回 `requires_payment_method` 而不是作废，且换卡重试后是否在同一 `PaymentIntent` 下产生 2 个 `Charge`？
2. 3DS 必触发测试卡会停在什么状态？

## 2. 实测数据与关键返回值
- **失败重试主单**：`pi_3Uq6xFBaNl2Bn8ju0esrDrxa`（100.00 USD）
  - 第 1 次刷余额不足测试卡（尾号 `9995`）：返回 `HTTP 402`，`error.code = card_declined`，`decline_code = insufficient_funds`。回查状态确认为 **`requires_payment_method`**。
  - 第 2 次在同一 `PaymentIntent` 上换正常 Visa 卡（尾号 `4242`）：返回 `HTTP 200`，状态变为 **`succeeded`**，`latest_charge = ch_3Uq6xFBaNl2Bn8ju0wmVNQPM`。
  - 查询该 `PaymentIntent` 下关联的全部 `Charge`（共 2 笔）：
    - 失败记录：`ch_3Uq6xFBaNl2Bn8ju0jVHX8YR`（`status: failed`，`paid: false`，尾号 `9995`）
    - 成功记录：`ch_3Uq6xFBaNl2Bn8ju0wmVNQPM`（`status: succeeded`，`paid: true`，尾号 `4242`）
- **3DS 触发单**：`pi_3Uq6xNBaNl2Bn8ju07ZoSbXF` → 状态停在 **`requires_action`**，`next_action.type = redirect_to_url`。

## 3. 实测发现的隐藏坑位
- **刚确认完立刻查 `/v1/charges`，`balance_transaction` 字段返回 `null`**：这是因为账本流水入账存在短时异步延迟；几秒后再通过 `GET /v1/charges/{id}?expand[]=balance_transaction` 查询才拿到真实的 `txn_...`。**结论：不要在同步扣款接口返回瞬间就去抓 `balance_transaction` 入财务账，必须等异步对账或 Webhook 补偿。**
