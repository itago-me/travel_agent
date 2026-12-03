/**
 * POST /consultations/{id}/chat/stream 的 SSE 客户端。
 *
 * 浏览器原生 EventSource 只能发 GET、不能带自定义头,所以用 fetch 读流,
 * 自己按 SSE 规则分帧:帧之间以空行分隔,帧内 "data:" 行拼起来是一个 JSON。
 */
import { CSRF_HEADERS, seg, toApiError } from "./client";
import type { ChatTurnResult } from "./types";

export type StreamEvent =
  | { type: "token"; content: string }
  | { type: "tool"; name: string }
  | { type: "pause"; message: string }
  | { type: "resync"; message: string }
  | { type: "done"; result: ChatTurnResult }
  | { type: "error"; message: string };

/** 把一段 SSE 帧文本解析成事件;非 data 帧(注释、心跳)返回 null。 */
export function parseFrame(frame: string): StreamEvent | null {
  const data = frame
    .split(/\r?\n/)
    .filter((line) => line.startsWith("data:"))
    .map((line) => line.slice(5).replace(/^ /, ""))
    .join("\n");
  if (!data) return null;
  return JSON.parse(data) as StreamEvent;
}

/** 逐个产出事件。HTTP 层错误(401/403/404…)在流开始前以 ApiError 抛出。 */
export async function* streamChat(
  consultationId: string,
  message: string,
  signal?: AbortSignal,
): AsyncGenerator<StreamEvent> {
  const res = await fetch(`/consultations/${seg(consultationId)}/chat/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream", ...CSRF_HEADERS },
    body: JSON.stringify({ message }),
    signal,
  });
  if (!res.ok) throw await toApiError(res);
  if (!res.body) throw new Error("浏览器不支持流式响应");

  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += value;
      let boundary: RegExpExecArray | null;
      while ((boundary = /\r?\n\r?\n/.exec(buffer))) {
        const frame = buffer.slice(0, boundary.index);
        buffer = buffer.slice(boundary.index + boundary[0].length);
        const event = parseFrame(frame);
        if (event) yield event;
      }
    }
    // 服务端最后一帧之后可能没有空行
    const tail = parseFrame(buffer);
    if (tail) yield tail;
  } finally {
    reader.releaseLock();
  }
}
