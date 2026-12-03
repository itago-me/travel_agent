import { useQuery } from "@tanstack/react-query";
import { Card, Col, Empty, Result, Row, Segmented, Space, Statistic, Table, Typography } from "antd";
import { useState } from "react";
import { ApiError } from "../api/client";
import { metricsApi, qk } from "../api/endpoints";
import { formatNumber } from "../lib/format";

const WINDOWS = [
  { label: "近 15 分钟", value: 15 },
  { label: "近 1 小时", value: 60 },
  { label: "近 24 小时", value: 1440 },
  { label: "全部", value: 0 },
];

// 键来自 repository.metrics_snapshot:TURN_STOPPED_BY_<REASON> 去前缀后转小写
const STOP_LABELS: Record<string, string> = {
  budget: "工具调用预算耗尽",
  timeout: "单轮超时",
  step_limit: "达到步数上限",
};

/** 管理员专用;普通顾问请求 /metrics 会 403。 */
export function MetricsPage() {
  const [windowMinutes, setWindowMinutes] = useState(60);
  const w = windowMinutes || undefined;
  const { data, error, isPending } = useQuery({
    queryKey: qk.metrics(w),
    queryFn: () => metricsApi.get(w),
    refetchInterval: 30_000,
  });

  if (error instanceof ApiError && error.status === 403) {
    return <Result status="403" title="没有权限" subTitle="运行指标仅管理员可见。" />;
  }

  const stopped = Object.entries(data?.turns.stopped ?? {}).map(([type, count]) => ({ type, count }));

  return (
    <div className="metrics">
      <Space style={{ width: "100%", justifyContent: "space-between", marginBottom: 16 }} wrap>
        <Typography.Title level={4} style={{ margin: 0 }}>
          运行指标
        </Typography.Title>
        <Segmented options={WINDOWS} value={windowMinutes} onChange={(v) => setWindowMinutes(Number(v))} />
      </Space>

      <Row gutter={[16, 16]}>
        <Col xs={12} md={6}>
          <Card loading={isPending}>
            <Statistic title="对话轮次" value={data?.turns.total ?? 0} />
          </Card>
        </Col>
        <Col xs={12} md={6}>
          <Card loading={isPending}>
            <Statistic
              title="失败率"
              value={((data?.turns.error_rate ?? 0) * 100).toFixed(1)}
              suffix="%"
              valueStyle={{ color: (data?.turns.error_rate ?? 0) > 0.1 ? "#dc2626" : undefined }}
            />
          </Card>
        </Col>
        <Col xs={12} md={6}>
          <Card loading={isPending}>
            <Statistic title="延迟 P95" value={((data?.latency_ms.p95 ?? 0) / 1000).toFixed(1)} suffix="秒" />
          </Card>
        </Col>
        <Col xs={12} md={6}>
          <Card loading={isPending}>
            <Statistic title="平均 token / 轮" value={formatNumber(Math.round(data?.tokens.per_turn ?? 0))} />
          </Card>
        </Col>
      </Row>

      <Row gutter={[16, 16]} style={{ marginTop: 16 }}>
        <Col xs={24} md={12}>
          <Card title="延迟分布" loading={isPending}>
            <Row>
              {(["p50", "p95", "p99", "max"] as const).map((k) => (
                <Col span={6} key={k}>
                  <Statistic
                    title={k.toUpperCase()}
                    value={((data?.latency_ms[k] ?? 0) / 1000).toFixed(1)}
                    suffix="秒"
                  />
                </Col>
              ))}
            </Row>
            <Typography.Text type="secondary">样本 {data?.latency_ms.count ?? 0} 轮</Typography.Text>
          </Card>
        </Col>
        <Col xs={24} md={12}>
          <Card title="token 与工具" loading={isPending}>
            <Row>
              <Col span={8}>
                <Statistic title="输入" value={data?.tokens.input ?? 0} />
              </Col>
              <Col span={8}>
                <Statistic title="输出" value={data?.tokens.output ?? 0} />
              </Col>
              <Col span={8}>
                <Statistic title="工具调用 / 轮" value={data?.tools.per_turn ?? 0} />
              </Col>
            </Row>
          </Card>
        </Col>
        <Col xs={24}>
          <Card title="中断原因" loading={isPending}>
            {stopped.length === 0 ? (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="没有中断的轮次" />
            ) : (
              <Table
                size="small"
                rowKey="type"
                pagination={false}
                dataSource={stopped}
                columns={[
                  { title: "原因", dataIndex: "type", render: (t: string) => STOP_LABELS[t] ?? t },
                  { title: "次数", dataIndex: "count", align: "right" },
                ]}
              />
            )}
          </Card>
        </Col>
      </Row>
    </div>
  );
}
