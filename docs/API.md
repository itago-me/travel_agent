# 旅行顾问工作台 · 前端接口文档

> 版本：阶段 12（多顾问隔离 + Cookie 会话）
> 读者：负责 HTML / CSS / JS 的前端同学
> 后端：FastAPI（同一进程同时提供 API 与前端静态文件，**同源**）

---

## 0. 五分钟上手

### 0.1 起一个本地后端

```bash
# 仓库根目录
conda run -n travel pip install -e ".[dev]"        # 如果还没装
printf 'admin-pass-1\n' | TRAVEL_AGENT_DATABASE_BACKEND=sqlite \
  python -m travel_agent.cli create-consultant \
  --username admin --display-name 管理员 --role ADMIN --password-stdin

TRAVEL_AGENT_DATABASE_BACKEND=sqlite python -m travel_agent.cli serve --port 8077
# 或者：TRAVEL_AGENT_DATABASE_BACKEND=sqlite python -m travel_agent.api
```

打开 <http://127.0.0.1:8077/docs> 可以看到自动生成的 OpenAPI 文档，可以直接在页面上试。

### 0.2 前端放在哪

把构建产物放到仓库的 **`web/dist/`**（或用环境变量 `TRAVEL_AGENT_WEB_DIR` 指定别的目录），
后端启动时会自动把该目录挂到 `/`：

```text
web/dist/index.html   →  GET /
web/dist/app.js       →  GET /app.js
```

**目录不存在时后端不会报错，只是不挂载**（此时 `/` 返回 404）。

**单页应用回退**：没有扩展名、且不以 API 前缀（`/auth`、`/consultations`、`/customers`、
`/metrics`、`/health`、`/docs`、`/openapi.json`）开头的路径，找不到文件时返回 `index.html`，
所以刷新 `/c/<id>` 能正常打开。前端路由**不能**使用这些 API 前缀。缺失的静态资源
（如 `/assets/x.js`）仍然是 404。所以本地开发可以反过来：
让前端 dev server 代理到 `http://127.0.0.1:8077`，但**必须保证浏览器看到的是同源**
（见 1.2），否则 cookie 不会发送。

---

## 1. 三条铁律（先看这个，能避免 80% 的坑）

### 1.1 认证靠 Cookie，前端**不要**手动加任何认证头

登录成功后，服务端通过 `Set-Cookie` 下发会话 cookie：

```http
Set-Cookie: session=<43 字符随机串>; HttpOnly; Secure; SameSite=Lax; Path=/
```

| 属性 | 对前端的含义 |
|---|---|
| `HttpOnly` | **JS 读不到** `document.cookie` —— 这是设计，不要试图读 |
| `Secure` | 只在 HTTPS（或 `http://localhost` / `127.0.0.1`）发送 |
| `SameSite=Lax` | 跨站发起的 POST 不会带上 |

所以请求只要这样写就够了：

```js
// ✅ 同源请求，浏览器自动带 cookie
const res = await fetch("/consultations");

// ❌ 不要这样：没有 Authorization 头这回事
// fetch("/consultations", { headers: { Authorization: `Bearer ${token}` } })
```

如果前后端不同源（例如前端在 `:5173`、后端在 `:8077`），必须：

```js
fetch("http://127.0.0.1:8077/consultations", { credentials: "include" });
```

并且后端要配 CORS + `allow_credentials`。**当前后端没有配**，所以推荐直接用同源部署
（把构建产物放进 `web/dist/`），省去全部麻烦。

### 1.2 所有写操作必须带 `X-Requested-With`

后端有 CSRF 防护：**带会话 cookie 的 `POST` / `PUT` / `PATCH` / `DELETE` 请求，
缺少该头会返回 403。**

```js
const CSRF_HEADERS = { "X-Requested-With": "XMLHttpRequest" };

await fetch("/consultations", {
  method: "POST",
  headers: { "Content-Type": "application/json", ...CSRF_HEADERS },
  body: JSON.stringify({ customer_name: "张三", message: "想去杭州" }),
});
```

**值是什么不重要**（后端只检查这个头是否存在）。`GET` 不需要。

> 为什么这样就够：别的网站的表单发不出自定义头，带自定义头的跨站请求会触发 CORS 预检，
> 而服务端不批准外部来源。所以"头存在"约等于"这是同源页面发的"。

### 1.3 任何接口返回 401 → 跳登录页

```js
if (res.status === 401) {
  location.href = "/login.html";   // 或切到登录视图
  return;
}
```

`401` 的 `detail` 可能是"未登录"、"登录已超时，请重新登录"、"凭证无效"、"账号已停用"。
**前端不需要区分处理**，统一跳登录即可（文案可以原样展示）。

---

## 2. 通用约定

### 2.1 Base URL

所有路径都相对同源根，例如 `GET /consultations`。

### 2.2 时间格式

全部是 **ISO 8601 + UTC 时区偏移**：

```text
"2026-11-29T10:11:08.627416+00:00"
```

用 `new Date(str)` 可以直接解析，再按本地时区展示即可。

**例外**：`trip_requirements.start_date` 是纯日期 `"2027-05-01"`（没有时间部分）。

### 2.3 错误响应格式

所有错误都是同一个结构：

```json
{ "detail": "人类可读的中文说明" }
```

`422` 的 `detail` 是字符串（不是 FastAPI 默认的数组），因为我们显式抛了 `HTTPException`。

### 2.4 状态码表

| 码 | 什么时候 | 前端怎么处理 |
|---|---|---|
| `200` | 成功（含 `POST /auth/login`） | — |
| `204` | 成功且无响应体（登出） | 不要调 `.json()` |
| `400` | 参数语义错误（如 `status` 不是 `OPEN`/`CLOSED`、PATCH 空请求体） | 展示 `detail` |
| `401` | 未登录 / 会话过期 / 账号停用 / 登录账密错误 | 跳登录（登录页则展示 `detail`） |
| `403` | 缺 `X-Requested-With`；或非管理员访问 `/metrics` | 检查请求头 / 提示无权限 |
| `404` | 会话不存在 **或 不是你的**（两者故意不可区分） | 跳回列表并提示"找不到该会话" |
| `422` | 参数校验失败（如 `limit` 越界、缺必填字段） | 通常是前端 bug |
| `429` | 登录失败次数过多被限速 | 展示 `detail`，按钮禁用 `Retry-After` 秒 |

### 2.5 枚举值

| 字段 | 取值 | 含义 |
|---|---|---|
| `status`（会话） | `OPEN` / `CLOSED` | 进行中 / 已结束 |
| `role`（顾问） | `CONSULTANT` / `ADMIN` | 顾问 / 管理员 |
| `messages[].role`（详情接口） | `user` / `assistant` / `tool` | 人类 / 模型 / 工具结果 |
| `messages[].type`（聊天接口） | `human` / `ai` / `tool` | 同上，**但字段名不同，见 §10** |

---

## 3. 认证

### 3.1 登录

```http
POST /auth/login
Content-Type: application/json
X-Requested-With: XMLHttpRequest     ← 若浏览器里残留旧 cookie，缺它会 403

{ "username": "alice", "password": "alice-password" }
```

**成功 `200`**，同时下发会话 cookie：

```json
{
  "id": "7ddbedc3-9483-433f-821f-e7b9871f42af",
  "username": "alice",
  "display_name": "爱丽丝",
  "role": "CONSULTANT",
  "is_active": true
}
```

**失败**：

| 情况 | 码 | `detail` |
|---|---|---|
| 用户名不存在 / 密码错 | `401` | `"用户名或密码错误"`（两种情况文案相同，防账号枚举） |
| 账号被停用 | `401` | `"账号已停用"` |
| 连续失败过多 | `429` | `"尝试过于频繁，请 N 秒后再试"` + 响应头 `Retry-After: N` |
| 带了旧 cookie 又没带 CSRF 头 | `403` | 加 `X-Requested-With` 即可 |

**默认限速**：同一 `(用户名, IP)` 连续失败 5 次后锁 5 分钟。登录成功会清零计数。

### 3.2 我是谁

```http
GET /auth/me
```

返回同 `3.1` 的用户对象。**页面加载时先调它**：成功 → 进工作台；`401` → 去登录页。

也可以用 `role` 决定是否显示"全部客户"等管理员入口。

### 3.3 登出

```http
POST /auth/logout
X-Requested-With: XMLHttpRequest
```

返回 `204`（无响应体）。**幂等**：没登录时调用也返回 `204`。

调用后服务端会话立即作废，前端再发任何业务请求都会 `401`。

---

## 4. 工作台列表

```http
GET /consultations?status=OPEN&q=张&limit=20&offset=0
```

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `status` | `OPEN` \| `CLOSED` | 不筛选 | |
| `q` | string | 不筛选 | 按**客户姓名**模糊匹配（不支持别的字段） |
| `limit` | int | `20` | **必须 1..100**，越界返回 `422` |
| `offset` | int | `0` | 从 0 开始 |

**响应 `200`**：

```json
{
  "items": [
    {
      "id": "cff55bb2-4277-4407-9ba1-42ee89d25599",
      "consultant_id": "7ddbedc3-9483-433f-821f-e7b9871f42af",
      "created_by": "7ddbedc3-9483-433f-821f-e7b9871f42af",
      "customer_id": "legacy:张三",
      "customer_name": "张三",
      "status": "OPEN",
      "created_at": "2026-11-29T10:11:08.627416+00:00",
      "updated_at": "2026-11-29T10:11:08.630643+00:00",
      "consultant_name": "爱丽丝"
    }
  ],
  "total": 1,
  "limit": 20,
  "offset": 0
}
```

**要点**：

- `total` 是**当前筛选条件下的总数**，用它算页数：`ceil(total / limit)`。
- 顾问登录时只能看到自己的；管理员能看到全部（`consultant_name` 就是为管理员视图准备的）。
- `created_by` 是"建档人"，`consultant_id` 是"现在负责的人"。目前两者总相同（转移功能未做）。
- 列表**不返回消息内容**，要展示"最后一条消息"需要另外拉详情。

---

## 5. 会话详情

```http
GET /consultations/{consultation_id}
```

```json
{
  "consultation_id": "cff55bb2-...",
  "thread_id": "160666fd-...",
  "customer_id": "legacy:张三",
  "customer_name": "张三",
  "status": "OPEN",
  "trip_requirements": {
    "destination": "杭州",
    "start_date": "2027-05-01",
    "traveler_count": 2,
    "budget": 8000.0
  },
  "planning_constraints": {},
  "messages": [
    { "role": "user", "content": "想去杭州，2人，5月1到3日，预算8000" },
    { "role": "assistant", "content": "好的，我先确认……" }
  ],
  "created_at": "...",
  "updated_at": "..."
}
```

**要点**：

- `messages` 是**完整历史**，直接按顺序渲染即可（`role` = `user` / `assistant` / `tool`）。
- `trip_requirements` 是**模型从对话中抽取的结构化需求**，可能为空 `{}`，字段会随对话逐步出现。
  推荐做成右侧"需求卡片"，字段有就显示、没有就显示"待确认"。
- `consultation_id` 与 `id` 的差异见 §10。

---

## 6. 新建客户会话

```http
POST /consultations
X-Requested-With: XMLHttpRequest

{ "customer_name": "张三", "message": "我是张三，想去杭州，2人，5月1-3日，预算8000" }
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `customer_name` | ✅ | 客户姓名 |
| `message` | ✅ | 第一句话（会作为第一条用户消息记录） |
| `customer_id` | ❌ | 外部客户 ID；不传则自动生成 `legacy:<customer_name>` |
| `consultant_id` | ❌ | **只有管理员有效**（代建）。普通顾问传了会被忽略，归属永远是登录者 |

**响应 `200`**：

```json
{
  "consultation_id": "fd069d28-...",
  "thread_id": "0b49707c-...",
  "status": "OPEN",
  "trip_requirements": {}
}
```

> 注意这里返回的是 `consultation_id`，不是 `id`。

**创建后建议立即跳转到详情页**，并提示"AI 正在识别需求"（需求抽取实际发生在下一轮对话）。

---

## 7. 对话（核心）

两个版本，语义一致，二选一。

### 7.1 同步版

```http
POST /consultations/{id}/chat
X-Requested-With: XMLHttpRequest

{ "message": "预算 8000，孩子 6 岁" }
```

**响应 `200`**：

```json
{
  "consultation_id": "cff55bb2-...",
  "thread_id": "160666fd-...",
  "status": "COMPLETED",
  "answer": "已记下需求。",
  "tool_calls": [],
  "usage": { "input_tokens": 1234, "output_tokens": 88, "total_tokens": 1322, "reported": true },
  "messages": [
    { "type": "human", "content": "想去杭州…", "tool_calls": [] },
    { "type": "human", "content": "预算 8000", "tool_calls": [] },
    { "type": "ai",    "content": "已记下需求。", "tool_calls": [] }
  ]
}
```

**注意**：

- 这里的 `status` 是**本轮对话的状态**（`COMPLETED` / 其他），**不是**会话的 `OPEN`/`CLOSED`。
  不要把它写到会话状态上。
- `messages[].type` 用 `human`/`ai`，而详情接口用 `role: user/assistant`。见 §10。
- 一轮可能耗时 10~60 秒（模型 + 工具调用）。**同步版适合"发一条、等结果"的简单交互**，
  想要逐字显示请用流式版。

### 7.2 流式版（推荐用于聊天界面）

```http
POST /consultations/{id}/chat/stream
X-Requested-With: XMLHttpRequest

{ "message": "预算 8000" }
```

响应是 **SSE**（`text/event-stream`），每行一个 JSON：

```text
data: {"type":"token","content":"好"}
data: {"type":"token","content":"的"}
data: {"type":"tool","name":"search_hotels"}
data: {"type":"done","result":{ ...与同步版完全相同的对象... }}
```

| `type` | 含义 | 前端动作 |
|---|---|---|
| `token` | 模型文本增量 | 追加到当前气泡 |
| `tool` | 开始调用某个工具 | 可显示"正在查询酒店…" |
| `done` | 结束 | `result` 即同步版的响应体；用它刷新整页状态 |
| `error` | 失败 | 展示 `message`，把气泡标红 |
| `pause` | 有待审批的敏感操作，本轮不执行 | 展示 `message`；随后紧跟一个 `done` |
| `resync` | 会话历史需重建，本轮降级为非流式 | 展示 `message`；随后紧跟一个 `done` |

**⚠️ 前端必须注意：浏览器原生 `EventSource` 只能发 GET，而这里是 POST。**

所以要用 `fetch` + 手动读流：

```js
const res = await fetch(`/consultations/${id}/chat/stream`, {
  method: "POST",
  headers: { "Content-Type": "application/json", "X-Requested-With": "XMLHttpRequest" },
  body: JSON.stringify({ message }),
});

const reader = res.body.getReader();
const decoder = new TextDecoder();
let buffer = "";

while (true) {
  const { value, done } = await reader.read();
  if (done) break;
  buffer += decoder.decode(value, { stream: true });

  // 以空行分帧；这里简化处理，每行一个 data:
  const lines = buffer.split("\n");
  buffer = lines.pop();                 // 最后一行可能不完整，留到下一轮
  for (const line of lines) {
    if (!line.startsWith("data: ")) continue;
    const event = JSON.parse(line.slice(6));
    if (event.type === "token") appendToken(event.content);
    else if (event.type === "tool") showToolHint(event.name);
    else if (event.type === "done") applyResult(event.result);
    else if (event.type === "error") showError(event.message);
  }
}
```

`204`/`403`/`404` 等错误仍以普通 HTTP 状态码返回（在流开始之前），先检查 `res.ok`。

---

## 8. 方案（行程版本）

### 8.1 列表

```http
GET /consultations/{id}/itineraries
```

```json
[
  {
    "id": "045682d3-...",
    "version_number": 1,
    "payload": {
      "transport_option_id": "T1",
      "hotel_option_id": "H1",
      "attraction_option_ids": ["A1", "A2"],
      "observations": {
        "search_transport_options": { "provider": "sqlite", "options": [ { "option_id": "T1", "mode": "train", "...": "..." } ] },
        "search_hotel_options":     { "provider": "sqlite", "options": [ { "option_id": "H1", "name": "西湖国宾馆", "...": "..." } ] },
        "search_attractions":       { "provider": "sqlite", "options": [ { "option_id": "A1", "name": "西湖", "...": "..." } ] }
      },
      "budget": {
        "transport_total": 146.0, "hotel_total": 2560.0, "attractions_total": 150.0,
        "total": 2856.0, "budget_limit": 3000.0, "within_budget": true,
        "nights": 2, "traveler_count": 2
      }
    },
    "created_at": "2026-11-29T10:11:08.716107+00:00",
    "selected": false
  }
]
```

- 按 `version_number` 升序。
- **`selected` 标出客户已确认的那一版**，用它高亮，不必再发请求。
- `payload` 由 `service._record_itinerary_version` 从本轮搜索工具的**真实返回**生成：
  - `*_option_id` 只是 id，完整信息要到 `observations.<工具名>.options[]` 里按 `option_id` 查；
    选项字段见 `providers.py` 的 `TransportOption` / `HotelOption` / `AttractionOption`。
  - `budget` 在日期或价格不全时**整个缺失**。此时显示"暂未计算"，**不要在前端估算**——
    版本金额会用于核对预订审批。

**没有方案时返回空数组 `[]`**（不是 404）。

### 8.2 确认某一版

```http
POST /consultations/{id}/itineraries/{version_id}/select
X-Requested-With: XMLHttpRequest
```

请求体为空。**响应 `200`**：

```json
{
  "version_id": "045682d3-...",
  "version_number": 1,
  "payload": { "days": [...] }
}
```

> 注意返回的是 `version_id`，而列表项里叫 `id`。

这一步只是**内部状态变更**，不会对外发消息或下单。

---

## 9. 用量与客户偏好

### 9.1 本单 token 消耗

```http
GET /consultations/{id}/usage
```

```json
{ "consultation_id": "cff55bb2-...", "turns": 3, "input_tokens": 5200, "output_tokens": 640, "total_tokens": 5840 }
```

`turns` 只统计**上报了用量的轮次**：`turns: 0` 表示"没有数据"，不代表"没花钱"。

### 9.2 客户偏好（跨顾问共享）

```http
GET    /customers/{customer_id}/preferences
PUT    /customers/{customer_id}/preferences/{key}    body: {"value": "靠窗", "source": "api"}
DELETE /customers/{customer_id}/preferences/{key}
```

`GET` 响应：

```json
[
  {
    "customer_id": "cust-1",
    "preference_key": "seat",
    "value": "靠窗",
    "source": "api",
    "created_at": "...",
    "updated_at": "..."
  }
]
```

- 字段名是 **`preference_key`**，不是 `key`。
- `PUT` 返回 `{"ok": true}`；`DELETE` 返回 `{"ok": true}`，偏好不存在时 `404`。
- **偏好按 `customer_id` 存，所有顾问都能读写**（这是产品决定：客户属于公司，换顾问不该重新认识一遍）。
- 想拿到 `customer_id`：从会话详情里读（不传时为 `legacy:<姓名>`）。

---

## 10. 命名不一致清单（重要，别踩）

接口是分阶段长出来的，同一个东西在不同接口里名字不同。**下表是全部已知差异**：

| 概念 | 出现在 | 字段名 |
|---|---|---|
| 会话 ID | `GET /consultations` 的 `items[]` | `id` |
| | `GET /consultations/{id}`、`POST /chat`、`PATCH`、`/usage` | `consultation_id` |
| | `POST /consultations` | `consultation_id` |
| 消息角色 | `GET /consultations/{id}` 的 `messages[]` | `role`: `user` / `assistant` / `tool` |
| | `POST /chat` 的 `messages[]` | `type`: `human` / `ai` / `tool` |
| 方案版本 ID | `GET /itineraries` 的 `items[]` | `id` |
| | `POST /itineraries/{id}/select` 的响应 | `version_id` |
| 会话状态 | 会话本身 | `status`: `OPEN` / `CLOSED` |
| | `POST /chat` 的响应 | `status`: 本轮状态（`COMPLETED` 等），**不是会话状态** |

**建议**：在请求封装里做一次 normalize，把差异收敛掉，页面代码只认一种。

---

## 11. 页面 → 接口映射

### 11.1 登录页

| 动作 | 接口 |
|---|---|
| 提交 | `POST /auth/login` |
| 进页面前判断是否已登录 | `GET /auth/me` |

### 11.2 工作台（客户列表）

| 动作 | 接口 |
|---|---|
| 列表 / 分页 / 搜索 / 筛选 | `GET /consultations` |
| 新建客户 | `POST /consultations` |
| 顶部显示当前用户 | `GET /auth/me` |
| 登出 | `POST /auth/logout` |

### 11.3 客户详情 / 聊天

| 动作 | 接口 |
|---|---|
| 加载历史 | `GET /consultations/{id}` |
| 发消息（逐字显示） | `POST /consultations/{id}/chat/stream` |
| 发消息（简单版） | `POST /consultations/{id}/chat` |
| 需求卡片 | 同上响应里的 `trip_requirements`，或重新 `GET` |
| 客户偏好 | `GET/PUT /customers/{customer_id}/preferences` |
| 本单消耗 | `GET /consultations/{id}/usage` |
| 关闭会话 | `PATCH /consultations/{id}` `{"status":"CLOSED"}` |

### 11.4 方案对比

| 动作 | 接口 |
|---|---|
| 方案列表 | `GET /consultations/{id}/itineraries` |
| 高亮已确认 | 用列表项的 `selected` |
| 确认某版 | `POST /consultations/{id}/itineraries/{version_id}/select` |

### 11.5 管理员视图（当前没有独立页面，靠同接口切换）

管理员用同一套工作台，区别只有：

- `GET /consultations` 返回全部客户（`consultant_name` 显示负责人）
- `GET /metrics` 可用（普通顾问会 403）

---

## 12. 推荐的请求封装

```js
// api.js
const CSRF = { "X-Requested-With": "XMLHttpRequest" };

async function request(path, { method = "GET", body, ...rest } = {}) {
  const headers = { ...(body ? { "Content-Type": "application/json" } : {}) };
  if (method !== "GET") Object.assign(headers, CSRF);   // 写操作必须带

  const res = await fetch(path, {
    method,
    headers,
    body: body ? JSON.stringify(body) : undefined,
    ...rest,
  });

  if (res.status === 401) {
    location.href = "/login.html";
    throw new Error("未登录");
  }
  if (res.status === 204) return null;

  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error(data.detail || res.statusText), { res });
  return data;
}

export const api = {
  login: (username, password) => request("/auth/login", { method: "POST", body: { username, password } }),
  me: () => request("/auth/me"),
  logout: () => request("/auth/logout", { method: "POST" }),
  listConsultations: (query = {}) =>
    request("/consultations?" + new URLSearchParams(query).toString()),
  getConsultation: (id) => request(`/consultations/${id}`),
  createConsultation: (payload) => request("/consultations", { method: "POST", body: payload }),
  patchConsultation: (id, payload) => request(`/consultations/${id}`, { method: "PATCH", body: payload }),
  itineraries: (id) => request(`/consultations/${id}/itineraries`),
  selectItinerary: (id, versionId) =>
    request(`/consultations/${id}/itineraries/${versionId}/select`, { method: "POST" }),
  usage: (id) => request(`/consultations/${id}/usage`),
  preferences: (customerId) => request(`/customers/${customerId}/preferences`),
  setPreference: (customerId, key, value) =>
    request(`/customers/${customerId}/preferences/${key}`, { method: "PUT", body: { value } }),
};
```

---

## 13. 联调速查（curl）

```bash
BASE=http://127.0.0.1:8077
JAR=$(mktemp)     # 保存 cookie

# 登录
curl -s -c $JAR -H 'Content-Type: application/json' -H 'X-Requested-With: XMLHttpRequest' \
  -d '{"username":"admin","password":"admin-pass-1"}' $BASE/auth/login

# 列表
curl -s -b $JAR "$BASE/consultations?limit=5"

# 新建
curl -s -b $JAR -H 'Content-Type: application/json' -H 'X-Requested-With: XMLHttpRequest' \
  -d '{"customer_name":"张三","message":"想去杭州，2人"}' $BASE/consultations

# 聊天（流式）
curl -s -N -b $JAR -H 'Content-Type: application/json' -H 'X-Requested-With: XMLHttpRequest' \
  -d '{"message":"预算 8000"}' $BASE/consultations/<ID>/chat/stream

# 登出
curl -s -o /dev/null -w '%{http_code}\n' -b $JAR -X POST -H 'X-Requested-With: XMLHttpRequest' \
  $BASE/auth/logout
```

**401 最常见的原因**：忘了 `-c`/`-b`（cookie 没存/没带）、或写操作忘了 `X-Requested-With`。

---

## 14. 当前**没有**的接口（不要为它们设计页面）

| 你想要 | 现状 |
|---|---|
| 某一轮耗时 / 工具调用明细 | ❌ 没有（数据在库里，只是没暴露） |
| 操作历史（谁改了什么） | ❌ 没有 |
| 账号管理（增删改顾问） | ❌ 没有，只能运维用 CLI |
| 把客户转给别的顾问 | ❌ 没有 |
| 删除会话 | ❌ 没有，只有"关闭"（`CLOSED`） |
| 客户列表（独立的 `customers` 资源） | ❌ 没有，客户通过会话体现 |
| 全局报表 / 按顾问统计 | ❌ 只有 `/metrics` 的全局聚合 |

---

## 15. 三个业务规则（会影响页面文案）

### 15.1 别人的会话返回 404，不是 403

```text
顾问 A 请求顾问 B 的会话
    ↓
404 "consultation not found"
    ↓
与"这个 id 根本不存在"完全一样
```

**这是故意的**：403 会暴露"该 id 存在"，可用于枚举。所以页面统一提示"找不到该会话"
即可，不要写"无权访问"（那会泄露信息，也和后端不一致）。

### 15.2 客户偏好是**共享**的

换顾问接手同一个客户，偏好还在。所以界面上不要写"我的备注"，写"客户偏好"。

### 15.3 顾问看不到别人的数据，但管理员能看到全部

管理员的列表会显示负责人姓名（`consultant_name`）。顾问看到的列表里这个字段恒等于自己。

---

## 16. 建议的实施顺序

```text
① 登录页 + api.me() 的 401 跳转
      ↓ 验证 cookie 会话、CSRF 头这两条约定
② 工作台列表（分页 / 搜索 / 状态筛选）
      ↓ 验证 GET /consultations 的 total 与分页
③ 客户详情 + 聊天（先同步版，再流式）
      ↓ 核心体验，建议直接上流式
④ 方案列表 + 确认
      ↓ 验证 selected 高亮
⑤ 客户偏好 / 用量 / 关单
      ↓ 收尾
```

每一层都能独立验证，不需要等后端改东西。

---

## 附录：接口一览

| # | 方法 | 路径 | 说明 | 认证 |
|---|---|---|---|---|
| 1 | `POST` | `/auth/login` | 登录 | 无 |
| 2 | `POST` | `/auth/logout` | 登出（幂等） | cookie |
| 3 | `GET` | `/auth/me` | 当前用户 | cookie |
| 4 | `GET` | `/consultations` | 列表（分页/筛选/搜索） | cookie |
| 5 | `POST` | `/consultations` | 新建会话 | cookie |
| 6 | `GET` | `/consultations/{id}` | 详情（含全部消息） | cookie + 归属 |
| 7 | `PATCH` | `/consultations/{id}` | 改状态 / 改需求 | cookie + 归属 |
| 8 | `POST` | `/consultations/{id}/chat` | 对话（同步） | cookie + 归属 |
| 9 | `POST` | `/consultations/{id}/chat/stream` | 对话（SSE） | cookie + 归属 |
| 10 | `GET` | `/consultations/{id}/itineraries` | 方案列表（含 `selected`） | cookie + 归属 |
| 11 | `POST` | `/consultations/{id}/itineraries/{vid}/select` | 确认方案 | cookie + 归属 |
| 12 | `GET` | `/consultations/{id}/usage` | 本单 token 消耗 | cookie + 归属 |
| 13 | `GET` | `/customers/{cid}/preferences` | 客户偏好列表 | cookie |
| 14 | `PUT` | `/customers/{cid}/preferences/{key}` | 写偏好 | cookie |
| 15 | `DELETE` | `/customers/{cid}/preferences/{key}` | 删偏好 | cookie |
| 16 | `GET` | `/health` | 存活探针 | 无 |
| 17 | `GET` | `/metrics` | 全局指标 | 管理员会话或机器 token |

> `/health` 返回 `{"status":"ok","auth":"none"|"bearer"}`。
> 其中的 `auth` 是**历史遗留字段**，描述的是"有没有配置机器 token（只影响 `/metrics`）"，
> **与用户会话无关**。前端不需要用它判断登录状态，请用 `GET /auth/me`。
| 18 | `GET` | `/openapi.json` · `/docs` | 自动生成的接口文档 | 无 |
