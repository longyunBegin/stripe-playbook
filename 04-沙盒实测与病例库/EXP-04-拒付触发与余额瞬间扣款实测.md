# 实测卡编号：EXP-04 · 拒付测试卡触发争议与余额瞬间扣款实测

> **实测时间**：`2026-12-24 08:00:52 UTC`  
> **测试环境**：Stripe Test Mode  
> **API 版本**：`2026-12-16.endive`  
> **关联主干章节**：[第 4 章：拒付机制与 2026 VAMP 规则](../01-主干专栏/04-拒付机制与2026-VAMP规则.md)

## 1. 实测数据与关键返回值
- **交易对象**：`pi_3Uq6xXBaNl2Bn8ju1dSArT7v` / `ch_3Uq6xXBaNl2Bn8ju1BAIXfkX`（100.00 USD）
- **生成的拒付单**：`du_1Uq6xXBaNl2Bn8juQOQbA030`
  - `status`: **`needs_response`**
  - `reason`: **`fraudulent`**
  - `amount`: `10000`（100.00 USD）
  - 申诉截止时间 `evidence_details.due_by`: **`2027-01-01 23:59:59 UTC`**（约 8 天举证窗口）
- **瞬间生成的账本扣款流水**：
  - `id`: `txn_1Uq6xYBaNl2Bn8juKZjPS8Rg`
  - `type`: `adjustment`
  - `amount`: **`-10000`**（抽回本金 100 USD）
  - `fee`: **`1500`**（扣拒付处理费 15 USD）
  - `net`: **`-11500`**（合计瞬间扣除 115.00 USD）
  - `status`: **`available`**

## 2. 实测发现的非对称现金流冲击
对比 EXP-03 和 EXP-04 的 `status` 字段：**正向收款的钱要等 T+7（`pending`）才能用，但拒付扣款流水一生成就是 `available`（立刻从可用余额里划走 `-115.00 USD`）**。这就是高拒付业务现金流瞬间被抽干的直接账本原因。

![实测拒付0秒扣款对比](../assets/exp03_04_cashflow_asymmetry.png)
