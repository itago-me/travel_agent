import { Empty } from "antd";

export function EmptyWorkbench() {
  return (
    <div className="center-fill">
      <Empty description="从左侧选择一位客户,或新建客户会话" />
    </div>
  );
}
