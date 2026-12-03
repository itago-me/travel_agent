import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState } from "react";
import { qk } from "../api/endpoints";
import { streamChat } from "../api/stream";
import type { ChatTurnResult } from "../api/types";

export interface StreamState {
  /** 本轮已发出、尚未被服务端历史覆盖的用户消息 */
  pendingUser: string | null;
  /** 正在生成的助手气泡 */
  draft: string;
  /** 当前工具名 */
  tool: string | null;
  busy: boolean;
  error: string | null;
  /** pause / resync 等需要提示给顾问的消息 */
  notice: string | null;
}

const IDLE: StreamState = { pendingUser: null, draft: "", tool: null, busy: false, error: null, notice: null };

/**
 * 一个会话的流式对话状态。
 *
 * 流结束后不自己拼消息列表,而是让详情、方案、用量重新拉取,以服务端为准。
 * 切换会话或卸载时中止进行中的流,防止 A 客户的 token 写进 B 客户的气泡。
 */
export function useChatStream(consultationId: string) {
  const qc = useQueryClient();
  const [state, setState] = useState<StreamState>(IDLE);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    setState(IDLE);
    return () => abortRef.current?.abort();
  }, [consultationId]);

  const send = useCallback(
    async (message: string): Promise<ChatTurnResult | null> => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      setState({ ...IDLE, pendingUser: message, busy: true });

      let result: ChatTurnResult | null = null;
      try {
        for await (const event of streamChat(consultationId, message, controller.signal)) {
          switch (event.type) {
            case "token":
              setState((s) => ({ ...s, draft: s.draft + event.content, tool: null }));
              break;
            case "tool":
              setState((s) => ({ ...s, tool: event.name }));
              break;
            case "pause":
            case "resync":
              setState((s) => ({ ...s, notice: event.message }));
              break;
            case "done":
              result = event.result;
              break;
            case "error":
              throw new Error(event.message);
          }
        }
        setState((s) => ({ ...s, busy: false, tool: null }));
      } catch (error) {
        if (controller.signal.aborted) {
          setState((s) => ({ ...s, busy: false, tool: null, notice: "已停止生成" }));
        } else {
          setState((s) => ({ ...s, busy: false, tool: null, error: (error as Error).message }));
          // 401 等 HTTP 错误交给全局处理
          if ((error as { status?: number }).status === 401) throw error;
        }
      } finally {
        if (abortRef.current === controller) abortRef.current = null;
        await Promise.all([
          qc.invalidateQueries({ queryKey: qk.consultation(consultationId) }),
          qc.invalidateQueries({ queryKey: qk.itineraries(consultationId) }),
          qc.invalidateQueries({ queryKey: qk.usage(consultationId) }),
          qc.invalidateQueries({ queryKey: qk.consultations() }),
        ]);
        // 历史已刷新,临时气泡交还给服务端数据;出错时保留草稿方便顾问查看
        setState((s) => (s.error ? s : { ...s, pendingUser: null, draft: "" }));
      }
      return result;
    },
    [consultationId, qc],
  );

  const stop = useCallback(() => abortRef.current?.abort(), []);
  const dismiss = useCallback(
    () => setState((s) => ({ ...s, error: null, notice: null, pendingUser: null, draft: "" })),
    [],
  );

  return { ...state, send, stop, dismiss };
}
