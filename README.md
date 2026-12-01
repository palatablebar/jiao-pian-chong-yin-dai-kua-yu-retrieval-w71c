> 本地环境准备见 [RUNNING.md](RUNNING.md)。当前执行环境不提供 Docker，不要先尝试 `docker compose`。

# 胶片冲印袋跨语检索

冲印台解读收片袋上的跨语标记，匹配同城暗房已开放的工序与扫描设备。工程接收胶卷冲洗袋上混写的工艺标记和扫描规格，生成附适配暗房工序的冲印交接标签。

## 启动与演示

```sh
docker compose up -d --build --wait
docker compose exec -T app python -m filmbench.cli demo
docker compose exec -T app python -m pytest -q
```

`demo` 顺序展示当前结果、发布变更、更新后的结果、撤销后的恢复以及脏数据退化。演示使用临时库，服务数据留在 Compose 卷。`docker compose down` 后可再次启动并查询已有回执。

## 查询及版本操作

```sh
curl -sS http://127.0.0.1:18427/health
curl -sS http://127.0.0.1:18427/api/route-film -H 'Content-Type: application/json' --data-binary @sample_data/request.json
curl -sS http://127.0.0.1:18427/api/route-film -H 'Content-Type: application/json' --data-binary @sample_data/bag.json
docker compose exec -T app python -m filmbench.cli route-film --input sample_data/degraded.json
docker compose exec -T app python -m filmbench.cli bag B-2601
docker compose exec -T app python -m filmbench.cli history lab_aliases
```

API 规格在 `/openapi.json`，交互文档在 `/docs`。带 `bag` 袋号和 `rolls` 列表的请求按一袋多卷处理：逐卷定工艺出工单，回执每卷都有结果，整袋只给一个取件时间；暂无法出单的卷留下待补说明，凭袋号重跑同袋补齐时不重复出单。详见[袋级规则](docs/SPEC.md#一袋多卷)。版本发布和撤销文件位于 `sample_data/`，通过 `publish lab_aliases sample_data/publish.json` 或 `rollback lab_aliases sample_data/rollback.json` 提交。演示文件是固定日期的业务回放，查询换版后的情况要把请求的 `at` 改为相应生效时点。`review lab_aliases sample_data/publish.json` 可在发布前查看实际变更行、隔离记录，以及每个属性的前后分布。`receipt <标识>` 按标识回查审计回执。

服务默认绑定到本机。接入共享环境时由调用方提供身份认证，并限制发布、撤销和回执读取权限。

`POST /api/channels/{channel}/browse` 可按当前有效版本、时间和字段检查来源记录。文本与布尔输入直接按字段名精确检索，数值和时间使用 `_minimum` 或 `_maximum`，列表用 `_has`。可配合 `limit`、`offset` 或上一页返回的 `next_after_id`。该接口面向维护者。

[字段与版本约定](docs/SPEC.md)
