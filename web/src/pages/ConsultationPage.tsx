import { useQuery } from "@tanstack/react-query";
import { Button, Result, Skeleton } from "antd";
import { Link, useParams } from "react-router";
import { ApiError } from "../api/client";
import { consultationApi, qk } from "../api/endpoints";
import { ChatPanel } from "../components/ChatPanel";
import { SidePanel } from "../components/SidePanel";

export function ConsultationPage() {
  const { id = "" } = useParams();
  const { data, isPending, error } = useQuery({
    queryKey: qk.consultation(id),
    queryFn: () => consultationApi.get(id),
  });

  if (isPending) {
    return (
      <div className="page-fill">
        <Skeleton active style={{ padding: 24 }} paragraph={{ rows: 10 }} />
      </div>
    );
  }

  if (error) {
    // 别人的会话与不存在的会话都是 404,故意不区分(docs/API.md §15.1)
    const notFound = error instanceof ApiError && error.status === 404;
    return (
      <div className="page-fill">
      <Result
        status={notFound ? "404" : "error"}
        title={notFound ? "找不到该会话" : "加载失败"}
        subTitle={notFound ? "会话不存在,或不在你的负责范围内。" : (error as Error).message}
        extra={
          <Link to="/">
            <Button type="primary">返回列表</Button>
          </Link>
        }
      />
      </div>
    );
  }

  return (
    <div className="consultation">
      {/* key 让切换客户时彻底重建对话区,流状态不串 */}
      <ChatPanel key={data.id} consultation={data} />
      <SidePanel consultation={data} />
    </div>
  );
}
