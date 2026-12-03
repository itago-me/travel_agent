import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Badge, Button, Popconfirm, Tabs } from "antd";
import { consultationApi, qk } from "../api/endpoints";
import type { ConsultationDetail } from "../api/types";
import { ItineraryList } from "./ItineraryList";
import { PreferenceTable } from "./PreferenceTable";
import { RequirementCard } from "./RequirementCard";
import { UsageCard } from "./UsageCard";

export function SidePanel({ consultation }: { consultation: ConsultationDetail }) {
  const { data: versions } = useQuery({
    queryKey: qk.itineraries(consultation.id),
    queryFn: () => consultationApi.itineraries(consultation.id),
  });

  return (
    <aside className="side">
      <Tabs
        className="side-tabs"
        // 用语义化 styles 而不是覆盖内部类名:antd 大版本之间类名会变
        styles={{ content: { padding: 16 } }}
        defaultActiveKey="requirements"
        items={[
          {
            key: "requirements",
            label: "需求",
            children: (
              <>
                <RequirementCard consultation={consultation} />
                <UsageCard consultationId={consultation.id} />
                <StatusAction consultation={consultation} />
              </>
            ),
          },
          {
            key: "itineraries",
            label: (
              <span>
                方案 <Badge count={versions?.length ?? 0} size="small" color="#0f766e" showZero={false} />
              </span>
            ),
            children: <ItineraryList consultationId={consultation.id} versions={versions} />,
          },
          { key: "preferences", label: "客户偏好", children: <PreferenceTable customerId={consultation.customer_id} /> },
        ]}
      />
    </aside>
  );
}

/** 关闭 / 重新打开会话。没有删除接口,只有状态切换。 */
function StatusAction({ consultation }: { consultation: ConsultationDetail }) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const closed = consultation.status === "CLOSED";
  const toggle = useMutation({
    mutationFn: () => consultationApi.update(consultation.id, { status: closed ? "OPEN" : "CLOSED" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk.consultation(consultation.id) });
      qc.invalidateQueries({ queryKey: qk.consultations() });
      message.success(closed ? "会话已重新打开" : "会话已关闭");
    },
    onError: (error) => message.error((error as Error).message),
  });

  return closed ? (
    <Button block onClick={() => toggle.mutate()} loading={toggle.isPending}>
      重新打开会话
    </Button>
  ) : (
    <Popconfirm title="关闭这个会话?" description="关闭后不能继续对话,但可以重新打开。" onConfirm={() => toggle.mutate()}>
      <Button block danger loading={toggle.isPending}>
        关闭会话
      </Button>
    </Popconfirm>
  );
}
