# 实测卡编号：EXP-05 · `Idempotency-Key` 同参重放与篡改参数拦截实测

> **实测时间**：`2026-12-24 08:00:52 UTC`  
> **测试环境**：Stripe Test Mode  
> **API 版本**：`2026-12-16.endive`  
> **关联主干章节**：[第 7 章：幂等、Webhook 与版本演进](../01-主干专栏/07-工程深水区-幂等与Webhook与版本演进.md)

## 1. 实测数据与关键返回值
- **测试 Key**：`exp05-idemp-1798099275`
- **第 1 次请求（`amount=5000`）**：`HTTP 200`，创建 `pi_3Uq6xdBaNl2Bn8ju0D5bgmIx`。
- **第 2 次完全相同参数重放**：`HTTP 200`，原样返回 **`pi_3Uq6xdBaNl2Bn8ju0D5bgmIx`**（`same_pi_returned = true`，零重复建单）。
- **第 3 次用同一个 Key 把金额改成 `6000`**：Stripe 直接拦截，返回 `HTTP 400`：
  - `error.type`: **`idempotency_error`**
  - `error.message`: `"Keys for idempotent requests can only be used with the same parameters they were first used with. Try using a key other than 'exp05-idemp-1798099275' if you meant to execute a different request."`

## 2. 实测结论
服务端用 `内部订单号 + 动作` 生成 `Idempotency-Key` 时，只要参数没变就能安全防重；如果用户修改了购物车金额，业务侧**必须重新生成新的 `Idempotency-Key`**，否则会被 Stripe 400 拦截。
