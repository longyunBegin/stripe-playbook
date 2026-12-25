# 实测卡编号：EXP-02 · 手动预授权 `requires_capture`、部分请款释放余款与二次请款报错

> **实测时间**：`2026-12-24 08:00:52 UTC`  
> **测试环境**：Stripe Test Mode  
> **API 版本**：`2026-12-16.endive`  
> **关联主干章节**：[第 1 章：交易入口与完整交互](../01-主干专栏/01-交易入口与完整交互.md)

## 1. 验证问题
1. `capture_method: manual` 授权成功后状态与 `capture_before` 过期时间怎么展示？
2. 100 USD 预授权只请款 80 USD 后，剩下 20 USD 能否再请款第二次？

## 2. 实测数据与关键返回值
- **交易对象**：`pi_3Uq6xOBaNl2Bn8ju091Uoa2V` / `ch_3Uq6xOBaNl2Bn8ju0nZ3OVt7`
- **授权完成瞬间**：
  - `status`: **`requires_capture`**
  - `amount_capturable`: `10000`（100.00 USD）
  - `created`: `2026-12-24 08:01:02 UTC`
  - `capture_before`: **`2026-12-31 08:01:02 UTC`**（精确 7 天窗口）
- **第 1 次部分请款（80.00 USD）**：返回 `HTTP 200`，`status` 变 **`succeeded`**，`amount_received = 8000`，`amount_capturable` 归 `0`。
- **第 2 次故意补请余款（20.00 USD）**：Stripe 直接拦截，返回 `HTTP 400`：
  - `error.code`: `payment_intent_unexpected_state`
  - `error.message`: `"The remaining amount on this PaymentIntent could not be captured because the remainder of the authorized amount has been released."`

## 3. 实测结论
默认部分请款一旦提交，剩余预授权额度立即释放且不可二次捕获；需要多次分批扣款的业务必须走“保存 `PaymentMethod` 后发起新 `PaymentIntent`”或专门开通 Multicapture。
