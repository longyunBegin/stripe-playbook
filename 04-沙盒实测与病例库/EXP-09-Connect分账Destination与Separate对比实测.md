# 实测卡编号：EXP-09 · Connect Destination Charges vs Separate Charges & Transfers 流水与拒付归属实测

> **实测时间**：`2026-12-25 05:33–05:38 UTC`
> **测试环境**：Stripe Test Mode（`eden` 沙盒，2026-12-25 当日开通 Connect）
> **API 版本**：`2026-12-16.endive`
> **关联主干章节**：[第 8 章：多边平台分账——Connect 资金流](../01-主干专栏/08-多边平台分账-Connect资金流.md)
> **复现脚本**：[`scripts/run_exp09_connect.py`](../scripts/run_exp09_connect.py)（零依赖，强制 `sk_test_` 护栏）
> **原始数据**：[`assets/exp09_connect_results.json`](assets/exp09_connect_results.json)

## 1. 要验证的核心问题

1. Destination Charges 与 Separate Charges & Transfers 在**账本层**到底差在哪：`Transfer` 金额、`Application Fee` 对象、双方 `BalanceTransaction` 各长什么样？
2. 两种模式下发生拒付，扣款落在平台还是子商户？`application_fee` 退不退？
3. 子商户还没完成身份验证时，哪些能力可用、哪些被挡？

## 2. 前置事实：新集成强制 Accounts v2

- 沙盒未开通 Connect 时，API 建子商户直接报 400，须先在 Dashboard 开通（平台型、平台收款、平台承担负余额责任，责任确认勾选同时覆盖真实模式交易）。
- 开通后用 Accounts v1 `POST /v1/accounts` 建户仍被拒：新 Connect 集成强制改用 **Accounts v2** `POST /v2/core/accounts`（JSON + `Stripe-Version` 头）。v1 等价映射：`dashboard: "none"` ≈ 原 Custom；`defaults.responsibilities.fees_collector / losses_collector: "application"` = 平台承担费用与损失。外部银行账户仍可走 v1 端点 `POST /v1/accounts/{id}/external_accounts`。
- 本次两个子商户（SellerA `acct_1UqRDBBaNlta4JXe`、SellerB `acct_1UqRDWBaNlBJB6Z2`）能力状态：`recipient.stripe_balance.stripe_transfers = active`，`merchant.card_payments = pending`（`requirements` 剩地址、证件、SSN 验证未过）。结论先行：**收 Transfer 只需要 `stripe_transfers` 激活，不需要子商户完成全部身份验证**；但带 `on_behalf_of` 的 Destination Charge 会被挡（见 §5）。

## 3. Destination Charges 实测（$100，抽佣 $10）

参数：`amount=10000`、`application_fee_amount=1000`、`transfer_data[destination]=SellerA`、测试卡 `pm_card_visa`。

| 账本 | 流水 `type` | `amount` | `fee` | `net` | `status` |
|---|---|---:|---:|---:|---|
| 平台 | `charge` | +10000 | 320 | +9680 | `pending` |
| 平台 | `transfer` | −10000 | 0 | −10000 | `pending` |
| 平台 | `application_fee` | +1000 | 0 | +1000 | `pending` |
| SellerA | `payment` | +10000 | 1000 | +9000 | `pending` |

关键字段实测值：

- `Transfer.amount = 10000`，**转的是全额 $100，不是扣佣后的 $90**。抽佣靠另一条线回收：`ApplicationFee` 对象 `fee_1UqRDvBaNlta4JXe37fjwtmo`，`amount=1000`、`account=SellerA`、`charge=py_1UqRDvBaNlta4JXe2p5ddhFf`（子商户侧的 `destination_payment`，不是平台的 `ch_`）。SellerA 流水里 `payment` 的 `fee=1000` 就是这笔抽佣。
- 平台净得 = 9680 − 10000 + 1000 = **+$6.80**，即抽佣 $10 减 Stripe 手续费 $3.20，**Stripe 费由平台承担**，与第 8 章选型表一致。
- `transfer_group` 由 Stripe 自动生成（`group_pi_...`），不用自己传。
- **异步生成坑**：`confirm` 返回后立刻回读 `Charge`，`transfer`、`application_fee`、`balance_transaction` 三个字段全是 `null`，数秒后才回填。对账程序不能在支付成功回调里同步读这三个字段，必须靠 Webhook 或延迟回读（与 EXP-01 的 `balance_transaction=null` 同源）。

## 4. Separate Charges & Transfers 实测（$100 → A $60 + B $30）

参数：`transfer_group=exp09_sep_order_001` 收款后，手动建两笔 `Transfer`，均带 `source_transaction=ch_3UqRDwBaNl2Bn8ju077Uqosg`。

| 账本 | 流水 `type` | `amount` | `fee` | `net` | `status` |
|---|---|---:|---:|---:|---|
| 平台 | `charge` | +10000 | 320 | +9680 | `pending` |
| 平台 | `transfer`（→A） | −6000 | 0 | −6000 | `pending` |
| 平台 | `transfer`（→B） | −3000 | 0 | −3000 | `pending` |
| SellerA | `payment` | +6000 | 0 | +6000 | `pending` |
| SellerB | `payment` | +3000 | 0 | +3000 | `pending` |

- **没有 `Application Fee` 对象，也没有 `application_fee` 流水**。平台留存 $10 是「收款净额 9680 − 转出 9000 = +680」的算术差额，账本里没有任何一条记录说明这 $6.80 是抽佣。抽佣多少、对应哪个订单，全靠平台自建账本用 `transfer_group` 对齐——第 8 章「收付分离等于自建内部账本」的判断在账本层成立。
- 两种模式平台最终净得相同（+$6.80），差别只在账本形状：Destination 有显式抽佣对象可对账，Separate 只有差额。

## 5. 拒付扣款归属实测（`pm_card_createDispute`，$100）

| 模式 | 平台 `adjustment` 流水 | 子商户流水 | `application_fee` |
|---|---|---|---|
| Destination | `amount=-10000, fee=1500, net=-11500, status=available` | `payment +10000, fee=1000, net=+9000`，未被扣 | +1000 照常入账，**不因拒付退回** |
| Separate | 同上 `net=-11500, status=available` | 未被扣 | 无此对象 |

- 两种模式拒付都**只扣平台**：本金 $100 + 拒付费 $15 = $115，流水一生成就是 `available`（立刻从可用余额划走），而子商户那 $90 还躺在 `pending` 里没动。平台现金流先被抽干、再想办法追回，顺序不可逆。
- **Separate 模式的额外坑**：拒付已经生成之后，再对这笔 `Charge` 建 `source_transaction` 的 $90 `Transfer`，**居然成功了**，SellerA 照常收到 `payment +9000`。Stripe 不会因为原交易已拒付就拦截后续 Transfer。平台若在拒付后仍按原计划放款，等于本金被扣两次（拒付 −115 + 放款 −90），追回只能靠 Transfer Reversal。放款前必须自己查 `charge.disputed`。
- **未验证边界**：带 `on_behalf_of=SellerA` 的 Destination Charge 本次被 400 拒绝（`Your account cannot currently make charges... requirements which restrict the card_payments feature`），因为 SellerA 的 `card_payments` 还在 `pending`。所以「加了 `on_behalf_of` 拒付仍扣平台」这条本次**没有实测到**，仍是文档口径；要验它须先把子商户身份验证跑到 `card_payments=active`。附带结论：`on_behalf_of` 把子商户的验证状态变成了平台收款的前置条件，子商户资料没齐，平台连钱都收不了。

## 6. Transfer Reversal 追回实测

对 §3 的 Destination `Transfer`（$100）建 $90 Reversal：成功。平台生成 `transfer_refund +9000 pending`，SellerA 生成 `payment_refund -9000 pending`。子商户资金还在 `pending` 时也能追回，不必等可用；追回金额自选（本次追 $90 而非全额 $100，抽佣部分不随 Reversal 变动）。

## 7. 实测结论与避坑动作

1. **选型先看对账**：要显式抽佣对象、单订单单卖家，用 Destination；要一对多拆分，用 Separate 并自建清分账本，`transfer_group` 是唯一对齐键。
2. **Destination 转全额、抽佣另收**：资金测算别按「转 90」建模，平台账本会出现 −10000 的 `transfer` 和 +1000 的 `application_fee` 两条线。
3. **拒付永远先扣平台 $115 且即时可用**，两种模式无差别；子商户的钱要靠 Reversal 追，追不回就是平台坏账。风险准备金按「在途子商户余额 × 拒付率」计提，不能指望 Stripe 代扣子商户。
4. **放款前查拒付状态**：Separate 模式拒付后 Transfer 仍可成功执行，拦截责任在平台代码。
5. **回调里别同步读分账字段**：`charge.transfer / application_fee / balance_transaction` 异步回填，同步读必得 `null`。
6. **新集成直接上 Accounts v2**：v1 建户已被拒；`stripe_transfers` 激活即可收款分账，`card_payments` 未激活时 `on_behalf_of` 收款会被挡，入驻流程要按这个顺序设计。
