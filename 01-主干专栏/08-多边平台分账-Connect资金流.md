# 第 8 章：多边平台分账——Stripe Connect 如何绕开“二清”红线

> **文档状态**：`v1.0（沙盒已验）`  
> **最近核验日**：`2026-12-25`  
> **动态参数依赖**：费率、API 版本与卡组织红线统一以 [动态规则与参数基准表（2026）](../02-动态规则与参数基准表.md) 为准  
> **贯穿交易样本**：内部订单 `order_20261224001`（100.00 USD）↔ `pi_3Qdemo001` ↔ `ch_3Qdemo001` ↔ `txn_3Qdemo001` ↔ `po_1Qdemo001`  
> **阅读顺序**：上一篇 [第 7 章：幂等、Webhook 与版本演进](07-工程深水区-幂等与Webhook与版本演进.md) ｜ 下一篇 [第 9 章：跨境本地支付与选型边界](09-跨境本地支付与选型边界.md)

如果你做的不是自营电商，而是 Uber、Airbnb、Shopify、外卖平台这类多边平台（买家付一笔钱，平台抽 10%，90% 分给司机/房东/商家），你会立刻撞上一道高压线：**非法二清（无牌资金归集与二次清算）**。

在各国金融监管眼里，**只要买家的钱先打进平台的银行账户、再由平台手动转给卖家，平台就是在没有支付牌照的情况下替别人管钱和清分**，这是严重的合规违法。

Stripe Connect 的本质，就是让你**只发分账指令，手不碰属于卖家的那部分真钱**——所有卖家都在 Stripe 体系内开立子账户（Connected Account），资金在 Stripe 的持牌清算池内部划转，直接打进卖家银行卡。

### 三种核心资金流模式对比（选错后面改不动）

```mermaid
flowchart TB
    subgraph M1 ["1. Direct Charges (直连收款)"]
        direction LR
        B1["买家"] -->|"付 100"| S1["子商户账户<br/>扣 Stripe 费 / 扛拒付"]
        S1 -->|"抽佣 Application Fee"| P1["平台账户"]
    end

    subgraph M2 ["2. Destination Charges (目的地分账)"]
        direction LR
        B2["买家"] -->|"付 100"| P2["平台账户<br/>扣 Stripe 费 / 扛拒付"]
        P2 -->|"自动转出全额 100<br/>再以 Application Fee 收回抽佣 10"| S2["单个子商户账户"]
    end

    subgraph M3 ["3. Separate Charges & Transfers (收付分离)"]
        direction LR
        B3["买家"] -->|"付 100"| P3["平台账户<br/>扣 Stripe 费 / 扛拒付"]
        P3 -->|"按规则拆转给卖家 A"| S3A["子商户 A (如餐厅)"]
        P3 -->|"按规则拆转给卖家 B"| S3B["子商户 B (如骑手)"]
    end
```

| 选型维度 | Direct Charges（直连） | Destination Charges（目的地分账） | Separate Charges & Transfers（收付分离） |
|---|---|---|---|
| **谁是收款主体** | 子商户（买家账单看到的是店铺名，感知不到平台） | 平台（买家觉得自己在跟平台交易） | 平台 |
| **一笔钱能分给几个人** | 1 个子商户 | 1 个子商户 | **1 对多**（如购物车合并结算、外卖分给餐厅+骑手） |
| **谁付 Stripe 手续费** | 子商户 | **平台** | **平台** |
| **出拒付/负余额谁兜底** | 子商户 | **平台**（哪怕加了 `on_behalf_of` 依然扣平台余额！） | **平台** |
| **典型适用业务** | Shopify 独立站 SaaS、建站工具 | 网约车（单车单司机）、一对一服务撮合 | 综合电商购物车、外卖平台、先收款后指派服务者 |

**最贵的两个认知坑**：
1. **误以为加了 `on_behalf_of` 就不用扛拒付**：在 Destination Charges 里，`on_behalf_of` 只改变结算主体和账单显示名称，**一旦发生拒付，Stripe 照样直接从平台账户扣钱和拒付费**，平台必须自己去调 Transfer Reversal 从子商户账户往回追——如果子商户已经把钱提走了，这笔坏账平台自己咽。
2. **收付分离模式等于自建一套内部账本**：Stripe 只知道你什么时候转了多少钱给谁，不知道这笔钱对应哪个订单的哪件商品。一旦选了 Separate Charges & Transfers，平台后端必须自己维护严密的清分账本和释放规则。

---

## 沙盒实测校准记录（EXP-09，2026-12-25）

完整数据见 [EXP-09 实测卡](../04-沙盒实测与病例库/EXP-09-Connect分账Destination与Separate对比实测.md)，脚本 `scripts/run_exp09_connect.py`。校准结论：

1. **新集成强制 Accounts v2**：Accounts v1 建户已被拒，须用 `POST /v2/core/accounts`；`dashboard: "none"` 对应原 Custom，`fees_collector / losses_collector: "application"` 即平台承担费用与损失。子商户 `stripe_transfers` 能力激活即可收分账，不必等全部身份验证完成。
2. **Destination 转全额、抽佣另收**：$100 订单抽佣 $10，`Transfer.amount` 是 10000 不是 9000；平台账本三条线（`charge` 净 +9680、`transfer` −10000、`application_fee` +1000），净得 +$6.80，Stripe 手续费 $3.20 由平台承担。子商户账本 `payment` +10000、`fee` 1000、净 +9000。
3. **Separate 无抽佣对象**：$100 拆 A $60 + B $30，平台净得同为 +$6.80，但账本里只有收款与两笔转出，抽佣是算术差额、无记录可对。`transfer_group` 是唯一对齐键，自建清分账本不可避免。
4. **拒付只扣平台、即时到账**：两种模式均为平台 `adjustment` 流水 `net=-11500`（本金 100 + 拒付费 15）、`status=available` 立刻划走；子商户 $90 未被动，`application_fee` 不因拒付退回。追回靠 Transfer Reversal（实测 $90 追回成功，子商户资金 `pending` 时亦可）。
5. **Separate 拒付后放款不被拦截**：原交易已拒付时再建 `source_transaction` 的 Transfer 仍成功，平台等于双重出款。放款前查 `charge.disputed` 是平台自己的责任。
6. **分账字段异步回填**：支付成功后立刻回读 `Charge`，`transfer / application_fee / balance_transaction` 全为 `null`，数秒后才有值；回调里同步读必踩坑。
7. **未验证边界**：`on_behalf_of` 变体因 SellerA 的 `card_payments` 尚在 `pending` 被 400 拒绝，本次未实测到「加了 `on_behalf_of` 拒付仍扣平台」；该结论目前仍为文档口径。附带事实：`on_behalf_of` 使子商户验证状态成为平台收款前置条件。
