import { LoadingOutlined, SendOutlined, StopOutlined } from "@ant-design/icons";
import { Alert, Button, Input, Tag, Typography } from "antd";
import { useEffect, useRef, useState } from "react";
import type { ConsultationDetail } from "../api/types";
import { useChatStream } from "../hooks/useChatStream";
import { toolHint } from "../lib/format";
import { MessageBubble } from "./MessageBubble";

/**
 * 中间对话区。历史来自会话详情;本轮的用户消息与流式回答作为临时气泡
 * 追加在末尾,流结束后详情重新拉取,临时气泡被真实历史替换。
 */
export function ChatPanel({ consultation }: { consultation: ConsultationDetail }) {
  const chat = useChatStream(consultation.id);
  const [input, setInput] = useState("");
  const scrollRef = useRef<HTMLDivElement>(null);
  const closed = consultation.status === "CLOSED";

  // 新内容到达时滚到底部
  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [consultation.messages.length, chat.draft, chat.pendingUser, chat.tool]);

  function submit() {
    const text = input.trim();
    if (!text || chat.busy || closed) return;
    setInput("");
    void chat.send(text);
  }

  return (
    <section className="chat">
      <header className="chat-header">
        <Typography.Title level={4} style={{ margin: 0 }}>
          {consultation.customer_name}
        </Typography.Title>
        <Tag color={closed ? "default" : "green"}>{closed ? "已结束" : "进行中"}</Tag>
      </header>

      <div className="chat-scroll" ref={scrollRef}>
        {consultation.messages.map((m, i) => (
          <MessageBubble key={i} role={m.role} content={m.content} />
        ))}
        {chat.pendingUser && <MessageBubble role="user" content={chat.pendingUser} />}
        {(chat.busy || chat.draft) && (
          <MessageBubble role="assistant" content={chat.draft} streaming={chat.busy} failed={!!chat.error} />
        )}
        {chat.tool && (
          <div className="tool-hint">
            <LoadingOutlined /> {toolHint(chat.tool)}
          </div>
        )}
        {chat.busy && !chat.draft && !chat.tool && (
          <div className="tool-hint">
            <LoadingOutlined /> 正在思考…(一轮通常需要 10~60 秒)
          </div>
        )}
      </div>

      {(chat.error || chat.notice) && (
        <Alert
          className="chat-alert"
          type={chat.error ? "error" : "info"}
          showIcon
          closable
          onClose={chat.dismiss}
          message={chat.error ?? chat.notice}
        />
      )}

      <footer className="chat-input">
        {closed ? (
          <Alert type="warning" showIcon message="会话已结束,如需继续请在右侧重新打开。" />
        ) : (
          <>
            <Input.TextArea
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="输入客户的需求或你的指令,Enter 发送,Shift+Enter 换行"
              autoSize={{ minRows: 2, maxRows: 6 }}
              disabled={chat.busy}
              onKeyDown={(e) => {
                // 中文输入法组字时的 Enter 不发送
                if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  submit();
                }
              }}
            />
            {chat.busy ? (
              <Button danger icon={<StopOutlined />} onClick={chat.stop}>
                停止
              </Button>
            ) : (
              <Button type="primary" icon={<SendOutlined />} onClick={submit} disabled={!input.trim()}>
                发送
              </Button>
            )}
          </>
        )}
      </footer>
    </section>
  );
}
