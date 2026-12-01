# 胶片冲印袋跨语检索数据与决策约定

业务回执含 `route-film` 的结果、各阶段来源版本及隔离计数。

## 请求与状态

查询由 `POST /api/route-film` 或 CLI 的 `route-film` 命令接收。请求示例位于 `sample_data/request.json`。`at` 是观察时刻，接受带时区 ISO 8601。省略时采用服务器 UTC 当前时间。

每个来源版本为不可变快照。`replace` 全量替换，`delta` 依据 `expected` 指定的上一版本应用记录级修改。`operation=remove` 仅用于增量发布。`effective` 指定生效时间，多次操作同一时点时按提交顺序。撤销将旧版本重新激活，旧的发布活动和回执仍可查询。

`starts`（含）和 `ends`（不含）在版本内部限制单条记录的可见区间。无效区间、错误类型和重复 ID 会隔离。未明确允许部分发布时，存在隔离行会终止整个发布。

请求在同一个 SQLite 读快照内选取所有生效版本。各阶段回执记录直接上游的指纹，指纹由渠道、发布流水、来源内容、上游和当次阶段结果计算。

## 来源与业务规则

| 来源 | 字段（必填，问号为可选） | 使用方式 |
|---|---|---|
| `bag_notation` | `trigger` text, `action` text, `skip` integer | 分离工艺词与后接否定词，保留底片宽度并规范全角工艺码。 |
| `lab_aliases` | `label` text, `process` text, `lab` text, `certainty` integer | 较可靠的工作室词典优先，负向工序始终不作为候选。 |
| `process_graph` | `origin` text, `target` text, `reversible` flag, `width` integer | 向下查找工艺等价节点，检查重复路径、禁用边以及循环路径。 |
| `chemistry_options` | `process` text, `lab` text, `tray` text, `available` flag, `frames` integer, `turnaround` integer | 按液槽容量和暗房班次筛工序，禁用液槽不被替代工艺的可达性抵消。 |
| `scan_constraints` | `process` text, `scanner` text, `width` integer, `max_dpi` integer, `online` flag | 匹配片宽与实际可达扫描精度，工序合格但机器不适配时无标签。 |
| `lab_ticket` | `process` text, `prefix` text, `desk` text, `active` flag | 按照已批准的工艺码签发交接标签，旧码不可用于当前液槽。 |

## 输出

`status=served` 表示已完成裁决。业务空集仍返回一份回执。`result.items` 为按业务顺序选出的对象，`result.reasons` 逐项说明排除或降级。缺失生效版本时返回 `unavailable`，写入遇到过期的 `expected` 返回 HTTP 409。

样例中混入缺字段、空区间和同 ID 上下游冲突。查询使用干净的有效行，隔离内容可通过来源历史回查。

## 一袋多卷

同一袋可装多卷，各卷标记分别书写。带袋号的请求走袋级流程（示例 `sample_data/bag.json`），仍由 `POST /api/route-film` 或 CLI `route-film` 接收；`GET /api/bags/{bag}` 或 CLI `bag <袋号>` 回查已存袋况。

```json
{
  "bag": "B-2601",
  "lab": "pier",
  "dpi": 2400,
  "rolls": [
    {"roll": "roll-1", "label": "Ｃ－４１ colour 35mm no push"},
    {"roll": "roll-2", "label": "mystery unmarked 35mm"}
  ]
}
```

规则：

- **逐卷定工艺**：每卷用本卷 `label` 单独跑完整六阶段。请求里的袋号和同袋其他卷不会进入该卷的路线，缺片宽、缺工艺词不会被邻卷补全。
- **每卷都有结果**：`result.rolls` 按卷给出 `status`。`issued` 附 `work_order`（工艺、液槽、扫描机、交接标签、`turnaround`、`ready_at`）；`pending` 附 `pending` 待补说明（缺在哪一阶段、原因、未识别词、阻断词）；`held` 表示本卷已核清但整袋策略暂不放行。
- **一个取件时间**：`result.pickup_at` 是整袋唯一的取件承诺，取已出单卷中 `ready_at` 最晚者，不早于任何已出单卷最慢工序；没有任何已出单卷时为空。
- **待补记录不丢**：暂无法出单的卷写入待补说明，按 `(袋,卷,说明指纹)` 落库。补齐后凭袋号重跑同袋（`supplements` 只带被补的卷即可），旧的待补说明关档并注明 `work_order_issued`，不会被静默删除；同一失败重跑只保留一条未结说明。
- **不重复出单**：工单按 `(袋,卷)` 唯一。重跑同一袋或补件时，已出单的卷沿用原工单与取件依据，不新增第二张。
- **放行策略**：`release` 可取 `roll`（默认，逐卷放行，先出能核清的卷）或 `bag`（整袋等齐才出单）。`bag` 下核清的卷先记为 `held`，全部核清后一起出单、共用一个取件时间；`release` 与 `pending` 原因都记在回执里，承诺与待补说明保持一致。

