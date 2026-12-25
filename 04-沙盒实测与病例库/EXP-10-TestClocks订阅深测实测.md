# 实测卡编号：EXP-10 · Test Clocks 订阅深测（试用 → 升级折算 → 续费失败重试 → 自动停权）

> **实测时间**：`2026-12-25 05:29–05:31 UTC`（模拟时间跨度 2026-12-25 至 2027-02-23）
> **测试环境**：Stripe Test Mode（`eden` 沙盒）
> **API 版本**：`2026-12-16.endive`
> **关联主干章节**：[第 10 章：商户实战指南](../01-主干专栏/10-商户实战指南-从零跑通Stripe核心业务.md)（订阅配置）
> **复现脚本**：[`scripts/run_exp10_testclocks.py`](../scripts/run_exp10_testclocks.py)（零依赖，强制 `sk_test_` 护栏）
> **原始数据**：[`assets/exp10_testclock_results.json`](assets/exp10_testclock_results.json)

## 1. 要验证的核心问题

此前沙盒只测过订阅首期扣款。本次用官方 Test Clocks（`POST /v1/test_helpers/test_clocks`）把订阅完整生命周期跑透：试用期结束自动扣款、中途升级的 Proration 按秒折算、续费失败后 Smart Retries 的真实重试节奏、重试耗尽后的自动停权形态，以及全程 Invoice 与事件时序。

## 2. 复现步骤与参数

- 建 Test Clock 冻结于 `2026-12-25 05:29 UTC`，客户挂时钟（`test_clock` 参数），绑 `pm_card_visa` 为默认付款方式。
- 价格：Basic $19/月、Pro $49/月。订阅 `trial_period_days=14`。
- 时钟推进四段：+15 天（试用结束）→ +25 天（周期中途升级，`proration_behavior=always_invoice`）→ 换失败卡 `pm_card_chargeCustomerFail`（可绑卡、扣款必失败）→ +46 天（续费失败）→ 分步推进观察重试，直至终局。每次推进后轮询时钟 `status=ready` 再读状态。
- 事件时序从 Events API 回读（87 条相关事件），实验结束删除时钟（连带删除其客户与订阅）。

## 3. 实测结果

### 3.1 试用期与首期扣款

| 模拟时点 | Subscription | Invoice |
|---|---|---|
| 2026-12-25 建订阅 | `trialing`，`trial_end=2027-01-08` | `OYG04GJA-0001`，`amount_due=0`，`status=paid`，行项目 `Free trial for 1 × EXP10 订阅演示` |
| 推进至 2027-01-09 | `active`，周期 01-08 → 02-08 | `OYG04GJA-0002`，$19 `paid`，`billing_reason=subscription_cycle`，`attempt_count=1` |

试用账单是真实生成的 $0 Invoice 且状态直接 `paid`，对账时要过滤 `amount_due=0` 的试用单，别当成收入。试用结束前有 `customer.subscription.trial_will_end` 事件（提前 3 天口径），可作提醒触点。

### 3.2 中途升级 Proration 按秒折算

周期 01-08 → 02-08（31 天），01-19 升级 Basic $19 → Pro $49，剩余 20 天。`always_invoice` 立即生成并扣款成功：

| Invoice 行项目 | 金额 |
|---|---:|
| `Unused time ... after 19 Jan 2027`（旧套餐未用抵扣） | −1226 |
| `Remaining time ... after 19 Jan 2027`（新套餐剩余应付） | +3161 |
| **应付合计** | **1935（$19.35）** |

验算：1900 × 20/31 = 1225.8 → 1226；4900 × 20/31 = 3161.3 → 3161；差额 1935。**按秒折算、逐行四舍五入到分**，与文档口径一致。升级不改变周期边界（仍 02-08 续费），`billing_reason=subscription_update`。事件顺序：`invoiceitem.created` ×2 → `invoice.created/finalized/paid/payment_succeeded`，伴随 `payment_intent.succeeded`、`charge.succeeded`。

### 3.3 续费失败与 Smart Retries 节奏

02-08 续费 $49 扣款失败：订阅转 `past_due`，Invoice `OYG04GJA-0004` 保持 `open`。重试节奏实测（`attempt_count` / `next_payment_attempt`）：

| 观察时点（模拟） | `attempt_count` | 下次重试 | Subscription |
|---|---:|---|---|
| 02-09 | 1 | 02-10 03:11 UTC | `past_due` |
| 02-12 | 3 | 02-13 14:36 UTC | `past_due` |
| 02-16 | 5 | 02-17 01:34 UTC | `past_due` |
| 02-23 | 9 | `null`（不再重试） | **`canceled`**，`canceled_at=2027-02-22 06:38 UTC` |

- 默认配置下 Smart Retries 约每 1–3 天重试一次，**共 9 次尝试、约 14 天**后放弃；订阅被**自动取消**（不是 `unpaid` 挂起），取消时点在周期开始后第 14 天。Invoice 本身仍停在 `open`，不会自动作废——财务上要自己决定 `void` 还是留作坏账。
- 每次失败固定三件套事件：`charge.failed` → `payment_intent.payment_failed` → `invoice.payment_failed`，另有 `invoice.updated` 更新 `next_payment_attempt`。全程 `invoice.payment_failed` 共 9 次，与 `attempt_count` 一一对应；终局事件 `customer.subscription.deleted`。
- `past_due` 期间订阅周期照常滚动（02-08 → 03-08），即用户在欠费的 14 天里名义上仍在周期内。停权时点（何时切断服务）必须由业务自己定：等 `canceled` 才停等于白送 14 天。

### 3.4 事件时序的坑：`created` 是真实时间

Events API 回读的 87 条事件，`created` 全部是实验当天的真实墙钟时间（2026-12-25 05:29–05:31 UTC），**不带模拟时间**。模拟时序只能从对象字段重建（`current_period_start/end`、`next_payment_attempt`、`canceled_at`）。用 Test Clocks 写自动化断言时，不要拿事件 `created` 排序或算间隔；Webhook 接收端同理，事件到达顺序可信、时间戳不可信。

## 4. 实测结论与避坑动作

1. **试用单是 $0 的真 Invoice**：收入对账过滤 `amount_due=0`；试用转付费无额外确认动作，时钟一到自动扣。
2. **Proration 按秒折算可验算**：逐行取整，差额即应付；`always_invoice` 立即扣，`create_prorations` 则攒到下期，选型影响现金流时点。
3. **默认催收窗口约 14 天 / 9 次尝试，终局是自动 `canceled`**：停权策略别等终局，`past_due` 起就应分级限权；终局后 `open` 的 Invoice 要人工处置。
4. **催收触点看 `next_payment_attempt`**：每次失败后该字段更新，可据此排客户提醒，而不是自己猜重试时间。
5. **Test Clocks 断言用对象字段不用事件时间**；删时钟即清客户与订阅，适合做可重复的订阅回归测试。
