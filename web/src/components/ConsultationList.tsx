import { PlusOutlined } from "@ant-design/icons";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Badge, Button, Empty, Input, List, Pagination, Segmented, Skeleton, Typography } from "antd";
import { useState } from "react";
import { NavLink, useSearchParams } from "react-router";
import { consultationApi, qk, type ListQuery } from "../api/endpoints";
import type { ConsultationStatus } from "../api/types";
import { fromNow } from "../lib/format";
import { NewConsultationModal } from "./NewConsultationModal";

const PAGE_SIZE = 20;

/**
 * 左侧客户列表。筛选、搜索、页码放在 URL 查询参数里:刷新、分享链接都不丢。
 * 注意查询参数挂在当前路由上(/ 或 /c/:id),切换客户时用 NavLink 保留它们。
 */
export function ConsultationList({ isAdmin }: { isAdmin: boolean }) {
  const [params, setParams] = useSearchParams();
  const [creating, setCreating] = useState(false);
  const status = (params.get("status") as ConsultationStatus | null) ?? undefined;
  const q = params.get("q") ?? "";
  const page = Math.max(1, Number(params.get("page") ?? 1) || 1);

  const query: ListQuery = { status, q: q || undefined, limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE };
  const { data, isPending, isFetching } = useQuery({
    queryKey: qk.consultations(query),
    queryFn: () => consultationApi.list(query),
    placeholderData: keepPreviousData,
  });

  function update(next: Record<string, string | undefined>) {
    const merged = new URLSearchParams(params);
    for (const [key, value] of Object.entries(next)) {
      if (value) merged.set(key, value);
      else merged.delete(key);
    }
    setParams(merged, { replace: true });
  }

  const search = params.toString() ? `?${params.toString()}` : "";

  return (
    <div className="list-pane">
      <div className="list-toolbar">
        <Button type="primary" icon={<PlusOutlined />} block onClick={() => setCreating(true)}>
          新建客户
        </Button>
        <Input.Search
          placeholder="按客户姓名搜索"
          allowClear
          defaultValue={q}
          onSearch={(value) => update({ q: value.trim() || undefined, page: undefined })}
        />
        <Segmented
          block
          value={status ?? "ALL"}
          options={[
            { label: "全部", value: "ALL" },
            { label: "进行中", value: "OPEN" },
            { label: "已结束", value: "CLOSED" },
          ]}
          onChange={(value) => update({ status: value === "ALL" ? undefined : String(value), page: undefined })}
        />
      </div>

      <div className="list-scroll">
        {isPending ? (
          <Skeleton active paragraph={{ rows: 6 }} style={{ padding: 16 }} />
        ) : data && data.items.length > 0 ? (
          <List
            dataSource={data.items}
            style={{ opacity: isFetching ? 0.6 : 1 }}
            renderItem={(item) => (
              <NavLink
                to={`/c/${item.id}${search}`}
                className={({ isActive }) => `list-item${isActive ? " active" : ""}`}
              >
                <div className="list-item-main">
                  <Typography.Text strong ellipsis>
                    {item.customer_name}
                  </Typography.Text>
                  <Badge
                    status={item.status === "OPEN" ? "processing" : "default"}
                    text={item.status === "OPEN" ? "进行中" : "已结束"}
                  />
                </div>
                <div className="list-item-meta">
                  {isAdmin && <span>负责人 {item.consultant_name}</span>}
                  <span>{fromNow(item.updated_at)}</span>
                </div>
              </NavLink>
            )}
          />
        ) : (
          <Empty style={{ marginTop: 48 }} description={q || status ? "没有符合条件的客户" : "还没有客户,点上方新建"} />
        )}
      </div>

      {data && data.total > PAGE_SIZE && (
        <div className="list-footer">
          <Pagination
            simple
            size="small"
            current={page}
            pageSize={PAGE_SIZE}
            total={data.total}
            onChange={(next) => update({ page: next > 1 ? String(next) : undefined })}
          />
        </div>
      )}

      <NewConsultationModal open={creating} onClose={() => setCreating(false)} />
    </div>
  );
}
