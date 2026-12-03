import { Card, Descriptions, Typography } from "antd";
import type { ConsultationDetail } from "../api/types";
import { formatRequirement, REQUIREMENT_FIELDS } from "../lib/format";

const KNOWN = new Set<string>(REQUIREMENT_FIELDS.map((f) => f.key));

/** 需求由模型从对话中逐步抽取;没有的字段显示"待确认"。 */
export function RequirementCard({ consultation }: { consultation: ConsultationDetail }) {
  const req = consultation.trip_requirements ?? {};
  const extra = Object.entries(req).filter(([key]) => !KNOWN.has(key));
  const constraints = Object.entries(consultation.planning_constraints ?? {});

  return (
    <Card size="small" title="出行需求" className="side-card">
      <Descriptions
        column={1}
        size="small"
        items={[
          ...REQUIREMENT_FIELDS.map(({ key, label }) => {
            const text = formatRequirement(key, req[key]);
            return {
              key,
              label,
              children: text || <Typography.Text type="secondary">待确认</Typography.Text>,
            };
          }),
          ...extra.map(([key, value]) => ({ key, label: key, children: formatRequirement(key, value) })),
        ]}
      />
      {constraints.length > 0 && (
        <>
          <Typography.Text type="secondary" className="sub-heading">
            规划约束
          </Typography.Text>
          <Descriptions
            column={1}
            size="small"
            items={constraints.map(([key, value]) => ({ key, label: key, children: formatRequirement(key, value) }))}
          />
        </>
      )}
    </Card>
  );
}
