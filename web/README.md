# 旅行顾问工作台 · 前端

Vite + React + TypeScript + Ant Design + TanStack Query。接口约定见 `../docs/API.md`。

```bash
npm install
npm run dev        # http://localhost:5173,API 代理到 127.0.0.1:8077(TRAVEL_AGENT_BACKEND 可改)
npm run build      # 类型检查 + 产物输出到 web/dist,后端启动时自动挂载到 /
```

| 目录 | 内容 |
|---|---|
| `src/api/` | `client.ts` 请求封装(CSRF 头、错误)· `endpoints.ts` 每个接口一个函数,并收敛字段命名差异 · `stream.ts` SSE 解析 · `types.ts` 数据类型 |
| `src/hooks/` | `useMe` 当前用户 · `useChatStream` 流式对话状态 |
| `src/pages/` | 登录、会话详情、管理员指标 |
| `src/components/` | 外壳、客户列表、对话区、右侧面板(需求 / 方案 / 偏好 / 用量) |

路由:`/login`、`/`、`/c/:id`、`/admin/metrics`。不要使用 API 前缀作为前端路由,原因见 `docs/API.md` §0.2。
