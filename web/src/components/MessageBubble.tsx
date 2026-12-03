import { ToolOutlined } from "@ant-design/icons";
import { Collapse } from "antd";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { ChatRole } from "../api/types";

interface Props {
  role: ChatRole;
  content: string;
  streaming?: boolean;
  failed?: boolean;
}

/**
 * 一条消息。助手回答按 Markdown 渲染(模型常输出列表、表格);
 * 工具结果是原始 JSON,默认折叠,避免淹没对话。
 * react-markdown 默认不渲染原始 HTML,模型输出里的标签不会被执行。
 */
export function MessageBubble({ role, content, streaming, failed }: Props) {
  if (role === "tool") {
    return (
      <div className="bubble-row tool">
        <Collapse
          size="small"
          ghost
          items={[
            {
              key: "t",
              label: (
                <span className="tool-label">
                  <ToolOutlined /> 工具结果
                </span>
              ),
              children: <pre className="tool-json">{pretty(content)}</pre>,
            },
          ]}
        />
      </div>
    );
  }

  return (
    <div className={`bubble-row ${role}`}>
      <div className={`bubble ${role}${failed ? " failed" : ""}`}>
        {role === "assistant" ? (
          <div className="markdown">
            <Markdown remarkPlugins={[remarkGfm]}>{content || (streaming ? "" : "(空回答)")}</Markdown>
            {streaming && <span className="caret" />}
          </div>
        ) : (
          <div className="plain">{content}</div>
        )}
      </div>
    </div>
  );
}

function pretty(content: string): string {
  try {
    return JSON.stringify(JSON.parse(content), null, 2);
  } catch {
    return content;
  }
}
