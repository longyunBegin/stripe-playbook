# 实测卡编号：EXP-07 · 高风险测试卡触发 Radar `risk_score` 与就地拦截实测

> **实测时间**：`2026-12-24 08:10:01 UTC`  
> **测试环境**：Stripe Test Mode  
> **API 版本**：`2026-12-16.endive`  
> **关联主干章节**：[第 6 章：收单风控与阈值博弈](../01-主干专栏/06-收单风控与阈值博弈.md)

## 1. 两组高风险测试卡对照实测

| 测试卡 | HTTP 状态 | `risk_level` | `risk_score` | `network_status` | `outcome.type` / 命中规则 |
|---|---|---|---|---|---|
| `pm_card_riskLevelElevated` | `200`（放行） | `elevated` | **`69`** | `approved_by_network` | `authorized`（默认不拦） |
| `pm_card_riskLevelHighest` | `402`（拦截） | `highest` | **`90`** | **`not_sent_to_network`** | `blocked` / `block_if_high_fraud_dispute_score` |

## 2. 两条一手实测发现
1. **`elevated`（69 分）默认直接放行**：默认配置下，哪怕模型已经打到 69 分（`elevated`），交易依然会送到卡组织并扣款成功（`ch_3Uq76BBaNl2Bn8ju0egVEF98`）。想对中高风险订单加保护，必须手动在 Radar 配置规则（如 `risk_score >= 65` 时触发 `request_3ds` 或进人工复核）。
2. **`highest`（90 分）在发往卡组织前就地拦截**：被拦截单 `ch_3Uq76CBaNl2Bn8ju0d9uUds7` 的 `network_status` 明确为 **`not_sent_to_network`**，说明 Radar 在把报文发给 Visa/发卡行之前就直接挡掉了，既省掉失败授权费，也不污染发卡行拒绝率与 VAMP 枚举指标。

![Radar风控分层实测图](../assets/exp06_07_08_batch2_visual.png)
