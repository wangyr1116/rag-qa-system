# 外部公开资料摘录与边界

> 本文件只整理可追溯的外部公开文档，用于理解通用支付 API 设计。外部平台规则不等于本项目教学沙箱已经实现；本项目实际行为以 `local_refund_runbook.md` 和门户源码为准。

## Stripe：退款金额使用最小货币单位

Stripe 退款文档说明，退款金额应使用整数表示，例如美分或账单币种的最小货币单位；退款不能超过 charge 剩余未退款金额。

来源：

- https://docs.stripe.com/refunds?dashboard-or-api=api
- https://stripe.com/docs/api/refunds/retrieve

可借鉴点：金额使用整数最小单位，并以服务端当前可退余额作为最终校验依据。

## Stripe：幂等键与参数一致性

Stripe 幂等文档说明，使用相同幂等键重试可以避免重复创建对象；如果相同键对应的请求参数与原始请求不同，幂等层会返回错误，防止误用。

来源：

- https://docs.stripe.com/api/idempotent_requests?javascript=false

可借鉴点：幂等键必须绑定规范化请求参数指纹；同键不同参数应冲突，而不是覆盖原请求。

## Stripe：网络错误后的未知结果处理

Stripe 高级错误处理文档说明，连接关闭时客户端可能不知道原始请求是否成功；应在保留窗口内使用相同幂等键和相同参数重试。如果仍无法确认结果，应查询对象、事件或联系支持，而不是更换键重复发起写操作。

来源：

- https://docs.stripe.com/error-low-level

可借鉴点：超时后的首要动作是查询或幂等重放，而不是直接判定失败并新增一笔退款。

## IETF 草案：幂等键请求头与并发请求

IETF `Idempotency-Key` HTTP Header 草案描述了首次请求、完成后重放和并发请求等场景。草案建议重复请求返回已完成操作的结果；原始请求仍在执行时的并发请求可返回冲突。

来源：

- https://www.ietf.org/archive/id/draft-ietf-httpapi-idempotency-key-header-07.html

注意：该文档是标准草案，不是已经全面生效的 RFC；不同支付平台的保留时间、状态码和并发处理可能不同。

## 本项目与外部资料的差异

本项目是本地 MySQL 教学沙箱，不接入真实支付渠道、银行清算、Webhook、风控、对账或异步退款处理。

本项目只持久化成功退款的幂等结果；业务校验失败不占用幂等键。这是为了便于初学者观察而明确限定的本地契约，不能表述成与 Stripe 完全一致。
