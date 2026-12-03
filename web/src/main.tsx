import { QueryCache, QueryClient, QueryClientProvider, MutationCache } from "@tanstack/react-query";
import { App as AntApp, ConfigProvider } from "antd";
import zhCN from "antd/locale/zh_CN";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, Navigate, RouterProvider } from "react-router";
import { ApiError } from "./api/client";
import { qk } from "./api/endpoints";
import { AppShell } from "./components/AppShell";
import { RequireAuth } from "./components/RequireAuth";
import "./lib/format";
import { ConsultationPage } from "./pages/ConsultationPage";
import { EmptyWorkbench } from "./pages/EmptyWorkbench";
import { LoginPage } from "./pages/LoginPage";
import "./styles.css";

/**
 * 任何请求返回 401 都意味着会话失效(docs/API.md §1.3)。
 * 把 me 置空,RequireAuth 看到后跳登录,不整页刷新。
 */
function onUnauthorized(error: unknown) {
  if (error instanceof ApiError && error.status === 401) {
    queryClient.setQueryData(qk.me, null);
    queryClient.removeQueries({ predicate: (q) => q.queryKey[0] !== "me" });
  }
}

const queryClient: QueryClient = new QueryClient({
  queryCache: new QueryCache({ onError: onUnauthorized }),
  mutationCache: new MutationCache({ onError: onUnauthorized }),
  defaultOptions: {
    queries: {
      // 4xx 是确定性结果,重试没有意义
      retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 2,
      refetchOnWindowFocus: false,
    },
  },
});

// 前端路由刻意不用 /consultations 等 API 前缀:刷新时这些路径会被后端当成 API 处理。
// 后端 _SpaStaticFiles 会把其余无扩展名路径回退到 index.html。
const router = createBrowserRouter([
  { path: "/login", element: <LoginPage /> },
  {
    element: (
      <RequireAuth>
        <AppShell />
      </RequireAuth>
    ),
    children: [
      { index: true, element: <EmptyWorkbench /> },
      { path: "c/:id", element: <ConsultationPage /> },
      // 仅管理员使用,按需加载
      { path: "admin/metrics", lazy: async () => ({ Component: (await import("./pages/MetricsPage")).MetricsPage }) },
    ],
  },
  { path: "*", element: <Navigate to="/" replace /> },
]);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ConfigProvider
      locale={zhCN}
      theme={{
        token: {
          colorPrimary: "#0f766e",
          borderRadius: 8,
          fontFamily:
            "system-ui, -apple-system, 'PingFang SC', 'Microsoft YaHei', sans-serif",
        },
      }}
    >
      <AntApp>
        <QueryClientProvider client={queryClient}>
          <RouterProvider router={router} />
        </QueryClientProvider>
      </AntApp>
    </ConfigProvider>
  </StrictMode>,
);
