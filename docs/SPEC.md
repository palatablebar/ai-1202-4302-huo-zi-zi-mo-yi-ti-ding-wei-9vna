# 活字字模异体定位接口与数据说明

工艺印刷排字员查询铅字复排字模借用单时，使用 `POST /api/locate-matrix`。可以在调用之前查看 `GET /healthz` 和 `GET /routes`。

## 查询契约

```json
{
  "at": 1796176800,
  "request": "replay-normal",
  "query": "借 老宝字",
  "facts": {
    "orientation": "mirrored",
    "series": "song",
    "before_year": 1965,
    "height_mm": 23.31,
    "height_slack": 0.05,
    "opens": 1796176800,
    "closes": 1796177100
  },
  "limit": 6
}
```

`request` 是同一身份下的幂等键。`at` 使用 UTC Unix 秒，省略时取当前时间。`limit` 范围为 1 至 20。已验证身份可通过 `follows` 指向自己的上一条请求，查询词「还有呢」会沿用原问题，并读取当前词典、目录与授权。相同请求键不能用于不同的输入。批量查询发送到 `POST /api/locate-matrix/batch`，请求体为 `{"queries":[...]}`，最多 24 条，整批使用同一个发布版号。

| 请求字段 | JSON 类型 | 示例 |
|---|---|---|
| `orientation` | 字符串 | `"mirrored"` |
| `series` | 字符串 | `"song"` |
| `before_year` | 整数 | `1965` |
| `height_mm` | 数值 | `23.31` |
| `height_slack` | 数值 | `0.05` |
| `opens` | 整数 | `1796176800` |
| `closes` | 整数 | `1796177100` |

查询也接受 ` 方向=值`，可直接提供 `orientation`。同一字段在两处给值时必须一致。

## 写入和发布

| 路由 | 关键字段 | 处理 |
|---|---|---|
| `POST /api/import` | `batch`, `rows` | 暂存待发布记录，返回通过数与隔离行。 |
| `POST /api/publish` | `expected`, `batch` 或 `aliases` | 对发布头做版本比较，生成新快照。 |
| `POST /api/rollback` | `expected`, `target` | 保留持续撤回标记与缩小后的授权范围。 |
| `POST /api/signals` | `event`, `target`, `kind`, `revision`, `at`, `data` | 按目标修订号写入实时事件，重试使用原事件键。 |
| `GET /api/state` | 操作员身份 | 查看版本历史和近期响应汇总。 |

发布响应的 `impact` 下用 `drawer_inventory` 展示本版业务目录。运行状态的 `traffic.drawer_loan` 汇总近期查询中实际出具的结果和拒绝原因。

来源行具有 `key`、`revision`、`label`、`body`、`market`、`group`、`opens`、`closes`、`audience`、`tags` 和领域专用的 `fields`。词典条目包括 `term`、`target`、`locale`、`from`、`until`、`priority` 与可选布尔 `sunset`。增量撤单只提交 `key`、`revision` 和 `withdraw: true`。时间窗口采用左闭右开。

### 俗称修订（别名退役）

一次 `publish` 提交的 `aliases` 是全量替换的、本次可生效的别名集合；服务只保存其中通过校验的条目。`sunset: true` 表示该词是被修订的旧俗称：

- 旧词必须在上一版词表中出现，且 `target`、`locale` 与原绑定一致，否则分别返回 `ALIAS_SUNSET_WITHOUT_HISTORY`、`ALIAS_SUNSET_BINDING_CHANGED`。
- `sunset` 旧词只对**仍在途**（存在未关闭预约窗口）的原借用单按其 `request` 标识开放改写；任何全新检索都看不到该词，等同已删除。
- 发布时刻旧词名下已无在途单据时，该词不进入新版词表，直接登记到 `alias_tombstones` 退役。
- 已退役（`ALIAS_RETIRED`）、已过期（窗口右端不晚于发布时刻，`ALIAS_WINDOW_EXPIRED`）或权限/撤回受限的词不得在后续发布中复活；回滚同样保留退役痕迹。
- 发布响应的 `alias_changes` 逐条给出 `added`、`updated`、`sunset`、`retired`、`removed`、`unchanged` 处置。

已签发借用单用同一 `request` 键再查时，允许请求时刻与借用窗口向前推进，但查询问题等标识字段不得变更（否则仍为 `REQUEST_ID_CONFLICT`）；再查始终按当前词典、目录与授权全链路重算，不回吐历史缓存，因此原抽屉一旦撤下，旧单不会继续指向失效位置。

## 检索与响应

本服务使用 `带 Dirichlet 平滑的词项似然比` 文本检索和 `exact` 辅助路径。每路先确定名次，再加总 `1 / (28 + rank)`。无权限和已停用记录不进入倒排集合。授权变动以当前时间和请求时间中较晚的时间核验，特征观测仍读取请求时点。每个返回结果附业务判定理由、来源和对象修订号。`metrics.considered` 等于 `eligible + withheld`，`rendered` 受结果数量上限约束。

`status=insufficient_evidence` 表示没有可返回的业务结果。常见请求错误包括 `OBJECT_REQUIRED`、`REQUEST_ID_CONFLICT`、`EDITION_ADVANCED`。写请求和读取发布状态要求配置的操作员令牌，匿名查询只能使用读者权限，不能承接其他查询的会话上下文。
