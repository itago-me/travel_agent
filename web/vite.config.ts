import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// 后端只对同源请求携带会话 cookie,且没有配置 CORS。开发期把 API 前缀代理到
// 后端,浏览器始终只看到 5173 一个源。前缀需与后端 api.py 的 _API_PREFIXES 一致。
const BACKEND = process.env.TRAVEL_AGENT_BACKEND ?? "http://127.0.0.1:8077";
const API_PREFIXES = ["/auth", "/consultations", "/customers", "/metrics", "/health", "/docs", "/openapi.json"];

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: Object.fromEntries(API_PREFIXES.map((prefix) => [prefix, { target: BACKEND, changeOrigin: false }])),
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
    // antd 单块约 1.1MB(gzip 360KB),内部工作台可接受
    chunkSizeWarningLimit: 1200,
    // 依赖单独成块:业务代码改动时浏览器仍能复用缓存的第三方库
    rolldownOptions: {
      output: {
        advancedChunks: {
          groups: [
            { name: "antd", test: /node_modules[\\/](antd|@ant-design|rc-|@rc-component)/ },
            { name: "markdown", test: /node_modules[\\/](react-markdown|remark-|micromark|mdast-|hast-|unified|unist-)/ },
            { name: "vendor", test: /node_modules/ },
          ],
        },
      },
    },
  },
});
