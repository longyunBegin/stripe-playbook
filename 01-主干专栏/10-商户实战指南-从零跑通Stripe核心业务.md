# 第 10 章：商户实战指南——如果我是商户，怎么从零跑通 Stripe 核心业务？

> **文档状态**：`v1.0（实战编排 + 结合 8 项沙盒实测）`  
> **最近核验日**：`2026-12-24`  
> **动态参数依赖**：费率、API 版本与卡组织红线统一以 `../02-动态规则与参数基准表.md` 为准  
> **阅读顺序**：上一篇 `09-跨境本地支付与选型边界.md` ｜ 下一篇 `无（进入 ../03-专题深潜库/）`

前面 00 到 09 章讲透了 Stripe 底层的金融约束、交互逻辑、账本对账和风控边界。这一章完全切换成**商户操盘手视角**：假设你今天刚注册好 Stripe 账号，准备给自己的电商、SaaS 或多边平台收第一笔钱，到底该按什么顺序配置后台、选哪种接入方式、怎么跑日常运营和财务对账，才能既不踩封号坑、又不白花冤枉钱。

![商户从0到1跑通Stripe六步全景路线图](../04-沙盒实测与病例库/assets/merchant_onboarding_blueprint.png)

---

## 第一步：开户与防封底线（收第一笔钱前必须配完的 3 件事）

很多新商户一上来就急着写代码接支付，结果跑通第三天账号被冻。从 PayFac 共享风险池的第一性原理出发，开户后写第一行代码之前，必须先锁死三件事：

1. **选对主体与结算币种，提前堵住 5.68% 的双重抽血**
   - 我们在 `EXP-08` 实测中已经验证：美金结算户收取法国 EUR 卡或英国 GBP 卡，叠加 1.5% 跨境卡费和 1.0% 换汇费，真实综合费率直接飙到 **5.64%–5.68%**。
   - **商户动作**：如果你的主力客户在欧洲或英国，尽量在对应地区注册主体开本地结算币种（如 EUR / GBP），或者在 Stripe 后台绑定多币种银行账户（如美元户 + 欧元户），让欧元收款原币种入欧元户，直接砍掉 1% 换汇费。
2. **把账单描述符（Statement Descriptor）写成买家一眼认出的名字**
   - 位置：Dashboard → `Settings` → `Business` → `Public details`。
   - **底层原因**：大量“服务纠纷”和“伪欺诈”拒付，仅仅是因为买家在信用卡账单上看到一串看不懂的公司注册简称（如 `HK XXX TECH LTD`），以为被盗刷直接点拒付。把描述符改成你的网站域名或产品品牌名，能直接压掉一大半冤枉拒付。
3. **严格隔离 Test Mode 与 Live Mode 两套密钥**
   - `pk_test_` / `sk_test_` 只用于开发和沙盒测试；`pk_live_` / `sk_live_` 严禁写死在代码库或发在聊天工具里，只放生产环境变量。
   - **最小权限原则**：如果只给财务跑对账脚本，去后台创建一个 **Restricted Key（受限密钥）**，只勾 `BalanceTransactions` 和 `Payouts` 的只读权限，绝不把全权限 `sk_live_` 到处发。

---

## 第二步：选对收银台接法（别一上来就自己造轮子）

Stripe 提供三种收钱的前端形态。**核心决策原则不是“哪种技术更酷”，而是“用最低研发成本先跑通转化率和 PCI 合规”**：

![商户收银台三选一与三大业务对象对照图](../04-沙盒实测与病例库/assets/merchant_integration_decision_matrix.png)

| 接法 | 你要写多少代码 | 最适合的商户阶段 | 底层利弊 |
|---|---|---|---|
| **Payment Links（收款链接）** | **0 行代码**（后台点几下生成 URL） | 卖单个课程、咨询、B2B 发账单、早期测品 | 5 分钟就能收钱；但无法深度绑定自有购物车和复杂状态机 |
| **Stripe Checkout（托管收银页）** | **极少**（后端调一次接口拿跳转链接） | **90% 的出海 SaaS 与独立站默认首选** | Stripe 替你维护高转化结账页，自动适配 3DS 弹窗、Apple Pay / Google Pay、优惠码、本地支付和算税；缺点是 URL 会跳到 Stripe 域名（可配自定义域名） |
| **Stripe Elements（嵌入式组件）** | **中等**（前端嵌 iframe + 后端管 `PaymentIntent`） | 强品牌定制、复杂购物车、需要和页面表单高度融合的业务 | 卡号输入框由 Stripe iframe 接管，你的服务器不碰卡号（合规仍维持最低 SAQ A）；但 3DS 状态处理、报错提示、移动端适配都得你自己写扎实 |

**一句话建议**：早期别碰 Elements，直接上 **Stripe Checkout** 1 天上线收钱；等月流水跑起来、确实需要把结账体验嵌进自己页面里，再切 Elements。

---

## 第三步：跑通三大主流核心业务（商户后台 + 系统怎么配）

### 场景 A：一次性电商 / 实体或虚拟商品
- **核心对象链**：`内部订单` ↔ `PaymentIntent` ↔ `Charge` ↔ `BalanceTransaction`
- **日常业务怎么配**：
  - 虚拟商品 / 现货电商：保持默认 `capture_method: automatic`，收到 `payment_intent.succeeded` Webhook 立刻发货。
  - 预售 / 缺货风险高 / 酒店租车：设为 `capture_method: manual`，先冻额度（`requires_capture`），仓库确认有货再调 capture 请款；代码必须读 `capture_before` 时间戳，防止 7 天过期自动释放（见 `EXP-02`）。
  - **关键防坑**：把自家订单号放进 `metadata` 方便客服在后台搜，但程序落库对账必须绑定不可变的 `pi_...` 和 `ch_...`。

### 场景 B：SaaS 订阅收费（最容易做错的业务）
不要自己写定时任务每个月调一次 `PaymentIntent` 扣款——订阅的脏活（扣款失败重试、中途升级按秒折算差价、发票生成、续费前提醒）Stripe Billing 已经封装好了：

```mermaid
flowchart LR
    A["1. 后台建 Product + Price<br/>（如 Pro 月付 $29 / 年付 $290）"] --> B["2. 用户下单创建 Subscription<br/>（自动绑卡 + 生成首期 Invoice）"]
    B --> C["3. 每月到期自动出 Invoice<br/>并驱动 PaymentIntent 扣款"]
    C -- "扣款成功" --> D["推送 invoice.paid<br/>服务端延长会员有效期"]
    C -- "余额不足/卡过期" --> E["触发 Smart Retries 自动催缴<br/>+ 发邮件让用户换卡"]
    E -- "多次失败" --> F["推送 customer.subscription.deleted<br/>自动停权止损"]
```

**做 SaaS 必开的两个“保命开关”**（Dashboard → `Settings` → `Billing`）：
1. **Smart Retries（智能重试）**：扣款失败别立刻把用户踢掉，打开 Smart Retries 让 Stripe 用机器学习挑发卡行最容易通过的时段自动重试 3–4 次，能凭空挽回大量非恶意流失。
2. **Customer Portal（客户自助门户）**：在你的产品设置页放一个“管理订阅 / 取消订阅”按钮，直接跳到 Stripe 托管的 Customer Portal，让用户一键换卡、下发票、点取消。**让想走的用户顺畅取消，是压低订阅制拒付率最有效的手段**——找不到取消按钮的用户，下一秒就会去找银行点拒付。

### 场景 C：多边平台分账（Connect）
- **第 1 步（卖家入驻）**：别自己写复杂的 KYC 表单收集卖家身份证和税号，直接走 **Connect Onboarding**，把卖家跳去 Stripe 托管页填完实名资料和收款银行卡，Stripe 替你过合规审核。
- **第 2 步（选定分账资金流）**：
  - 建站工具/独立店铺：选 **Direct Charges**（子商户自己付 Stripe 费和扛拒付，平台只抽 `application_fee`）；
  - 网约车/一对一撮合：选 **Destination Charges**（平台收款即时分给单个卖家，平台扛手续费和拒付）；
  - 外卖/综合购物车（一笔钱分给多个卖家）：选 **Separate Charges & Transfers**（平台先收款，再按履约节点拆分 `Transfer`，但平台必须自建内部清分账本）。

---

## 第四步：上线前必配的 3 条风控与拒付防线

我们在 `EXP-07` 实测中已经亲眼看到：**Stripe Radar 默认配置下，风险分高达 69 分（`elevated`）的交易依然会被直接放行！** 只有 90 分极高危才会被内置规则就地挡下。

所以商户切 Live 之前，去 Dashboard → `Radar` → `Rules` 必须手动补齐三条底线规则：
1. **中高风险强制弹 3DS（把盗刷锅甩给发卡行）**：加一条规则 `Request 3D Secure if :risk_score: >= 65`（低毛利虚拟商品可收紧到 `>= 50`）。
2. **校验防线全开**：开启 `Block if CVC verification fails`（CVV 错直接拦）和美国/英国卡的邮编校验（AVS）。
3. **防试卡攻击限频**：在自己结账接口对同 IP / 同账号加频率限制，配合前端人机校验（如 Turnstile / reCAPTCHA），防止黑产拿你页面刷几千笔失败授权打爆 Visa VAMP 枚举红线。

**如果真的收到拒付（Dispute）怎么办？**
- 后台 `Disputes` 出现争议单（或收到 `charge.dispute.created` Webhook）后，必须在截止日期前（通常 7–8 天，见 `EXP-04` 实测）提交证据：物流签收截图、账号登录 IP 与设备日志、用户勾选的服务条款、客服沟通记录。
- 如果是低金额且明显理亏的纠纷，**千万别硬扛申诉**，平时能提前退款就提前退——赢了官司也往往拿不回 15 美元拒付费，而且 TC15 拒付记录照样计入你的 VAMP 比率。

---

## 第五步：商户出款（付款）三条完整链路

把钱收进来只是前半段。真到运营阶段，商户往外付钱分**三条完全不同的资金链路**，每条线的规则和坑位都不同：

![Stripe商户收款-三路出款-三方对账全闭环图](../04-沙盒实测与病例库/assets/merchant_payin_payout_recon_loop.png)

### 出款链路 A：提现给自己（`Payout` → 对公银行账户）
- **配置入口**：Dashboard → `Settings` → `External payout accounts and scheduling`。
- **三种控款模式**：
  1. **Automatic Payout（自动打款，默认）**：资金到期从 `pending` 变 `available` 后（新户实测 T+7，稳定美国老户通常 T+2），按每日/每周/每月自动打包成一笔 `Payout` 打进对公户。
  2. **Manual Payout（手动控款）**：关闭自动打款，所有 `available` 资金留在 Stripe 余额里，由你的财务在后台或调 `POST /v1/payouts` 手动提现。**实战价值**：高退款或高拒付品类建议留一部分余额在账上当缓冲垫，防止刚提光余额就来一笔 0 秒扣 $115 的拒付把账户打成负数。
  3. **Instant Payout（加急秒到）**：支持部分地区借记卡/银行卡 30 分钟内到账，但 Stripe 会额外收一笔加急费（通常约 1%–1.5%），日常经营没必要开，只做应急。
- **退票兜底（`payout.failed`）**：如果对公账户变更、银行账号填错或银行风控拒收，`Payout` 会从 `in_transit` 变为 `failed`，资金退回 Stripe 余额。服务端必须监听 `payout.failed` 发告警，修好银行信息后再重发起。

### 出款链路 B：退钱给买家（`Refund`）
- **全额与多次部分退款**：后台 `Payments` 点 `Refund` 或调 `POST /v1/refunds`（传 `amount` 即可多次部分退款）。
- **毛利铁律（`EXP-03` / `EXP-06` / `EXP-08` 实测）**：无论全额还是部分退款，原始处理费与 1% 换汇费一律**不退**；部分退款 50% 会让留存实收的有效费率直接翻倍至 **6.40%**。
- **致命坑位：余额不足时退款会挂起甚至失败**
  - 如果你刚把余额提光，或者余额被拒付抽干，此时给买家发起退款，Stripe 不会帮你垫资，退款状态会卡在 `pending`（等待你账户有新收款或手动 Top-up 充值补足余额）。
  - 如果 **45 天内**余额依然不够，这笔退款会直接变成 `failed`（`failure_reason: insufficient_funds`），买家没收到钱极易反手发起拒付，损失扩大到本金 + $15 拒付费。

### 出款链路 C：付钱给第三方（卖家 / 创作者 / 供应商）
- **合规硬红线**：**绝不能拿普通 Stripe 收单余额直接给外部个人或供应商转账。** 普通收单账户只允许向你自己公司名下的对公银行户 `Payout`；把钱提进自己公户再手动转给卖家，在多数司法辖区直接踩中无牌“二清”红线。
- **正确出款路径**：
  - 平台分账给卖家/骑手/创作者：必须走 **Stripe Connect**，卖家先过 KYC 开立子账户（Connected Account），平台通过 `Transfer` 把钱在 Stripe 内部账本划给子账户，再由子账户 `Payout` 进卖家自己的银行卡（资金全程不碰平台对公户）。
  - 跨境批量给全球合作方发款：评估 Stripe Global Payouts 或基于稳定币轨道（Bridge）的打款产品，绕开 SWIFT 高额中转费。

---

## 第六步：三方对账落地与长短款处理 SOP

财务月底平不了账，根源几乎都是拿“业务订单表”直接硬怼“银行到账金额”。正确做法是跑**三方对账（业务订单表 ↔ Stripe `BalanceTransaction` ↔ 银行入账回单）**，把对账拆成两段：

### 1. 两段核心勾稽公式
- **第一段（业务表 ↔ Stripe 账本，核对每笔交易）**：
  用不可变 ID 链 `order_id ↔ pi_id ↔ ch_id ↔ txn_id` 逐笔核对：
  - 正向收款：`业务实收毛额 == BalanceTransaction.amount`（多币种需同时比对 `presentment_amount` 与 `exchange_rate`）
  - 退款校验：用 `Charge.amount_refunded` 核对累计已退金额（别只看布尔位 `refunded`，`EXP-06` 已实测部分退款时它仍为 `false`）
  - 净额验证：`BalanceTransaction.net == amount - fee`
- **第二段（Stripe 账本 ↔ 银行回单，核对每笔到账）**：
  以 `payout_id` 为聚合键：
  $$\text{银行实到金额} = \text{Payout.amount} = \sum (\text{该批次关联的所有 BalanceTransaction.net})$$
  凡是 `available_on` 落在下个月、状态仍为 `pending` 的流水，统一归入财务**“在途资金（Pending Balance）”**科目，跨月就能 100% 平掉。

### 2. 四类常见长短款排查与调账手册

| 长短款现象 | 最常见根因 | 排查动作 | 财务 / 研发处理 |
|---|---|---|---|
| **渠道有账、自家无单（长款 / 掉单）** | Webhook 漏推、签名验证失败或服务端超时未落库 | 用 `pi_id` 和 `metadata.order_id` 回查 Stripe Events 日志 | 确认未发货的：补单发货或原路全额退款；补齐定时回查兜底任务 |
| **自家已标记支付、渠道无账（短款）** | 研发误信前端回调发货，或误把 `processing` 当成 `succeeded` | 查 `PaymentIntent` 最终状态及关联的全部 `Charge` | 立刻停权/拦物流止损；修正发货开关为只认 `payment_intent.succeeded` |
| **笔数一致，但账面总差几美元或几美分** | 退款不退原始手续费（如每笔少 $3.20）、多币种换汇点差或退款汇损 | 导出 `BalanceTransaction` CSV，筛选 `type=refund` 与 `exchange_rate` | 不退的手续费计入“通道手续费支出”，汇率差异计入“汇兑损益”，不冲销原商品收入 |
| **银行实到金额比预期少一大截** | 新户 T+7 跨月在途、拒付 0 秒扣走本金+$15（`EXP-04`）、或触发滚动准备金（Reserve） | 按 `payout_id` 展开明细，筛出 `type=adjustment` 和 `reserve` 流水 | 在途挂“应收通道款”；拒付挂“待决拒付损失”，赢诉返还后再冲回 |

---

## 第七步：Test 切 Live 上线前 6 项防事故检查清单（Go-Live Checklist）

从测试环境切到正式收钱前，逐项打钩，漏一项都可能掉单或资损：

- [ ] **密钥全部替换**：生产环境已换成 `pk_live_` 和 `sk_live_`，测试卡逻辑彻底下线。
- [ ] **生产 Webhook 单独重建**：Test Mode 的 Webhook 不会自动同步到 Live Mode！必须在 Live Mode 重新配生产回调 URL，并把新的 **`Signing Secret（whsec_...）`** 更新到生产环境。
- [ ] **账单描述符与客服邮箱已填**：避免买家不认识账单引发无谓拒付。
- [ ] **Radar 中高风险 3DS 规则已在 Live Mode 生效**：确认 `risk_score >= 65` 弹 3DS 规则已开启。
- [ ] **API 版本已显式锁定**：在代码或 Workbench 固定当前测试通过的版本号（如 `2026-12-16.endive`），避免后台误升级破坏字段结构。
- [ ] **用自己真实银行卡跑完 1 笔 1 美元全流程**：真刷 1 美元 → 确认 Webhook 正常发货 → 后台手动发起全额退款 → 确认财务对账脚本能拉到这条 `BalanceTransaction`，再正式对外放量。
