# 03 · 专题深潜库（横向扩充区）

> 主干专栏（00–09 章）封顶不再膨胀。后续深入研究任何垂直模块，统一按“一篇一专题”的方式放在本目录下，并同步登记到根目录的 [导航看板与迭代日志](../00-导航看板与迭代日志.md)。

## 规划中的专题清单

- **专题 A：Stripe Billing 订阅引擎**
  - 核心约束：周期扣款失败挽回、中途升降级按秒折算（Proration）、Invoice 与 PaymentIntent 的绑定关系。
- **专题 B：Stripe vs Adyen / Checkout.com 真实通道对比**
  - 核心约束：费率结构（Blended vs IC++）、本地收单牌照覆盖、风控黑盒程度、多通道路由（Payment Orchestration）落地。
- **专题 C：多币种 FX 汇损与本地异步支付实测**
  - 核心约束：Presentment Currency vs Settlement Currency、本地钱包/银行转账的异步超时处理。
- **专题 D：稳定币轨道（Bridge）与全球打款演进**
  - 核心约束：绕开 SWIFT 代理行网络压缩跨境打款时间与汇损的真实机制与合规边界。
