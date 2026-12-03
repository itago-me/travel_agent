import { useQuery } from "@tanstack/react-query";
import { Card, Col, Row, Statistic, Typography } from "antd";
import { consultationApi, qk } from "../api/endpoints";

export function UsageCard({ consultationId }: { consultationId: string }) {
  const { data } = useQuery({
    queryKey: qk.usage(consultationId),
    queryFn: () => consultationApi.usage(consultationId),
  });

  return (
    <Card size="small" title="本单消耗" className="side-card">
      {!data || data.turns === 0 ? (
        // turns=0 表示没有上报数据,不代表没花钱(docs/API.md §9.1)
        <Typography.Text type="secondary">暂无用量数据</Typography.Text>
      ) : (
        <Row gutter={8}>
          <Col span={8}>
            <Statistic title="轮次" value={data.turns} />
          </Col>
          <Col span={8}>
            <Statistic title="输入 token" value={data.input_tokens} />
          </Col>
          <Col span={8}>
            <Statistic title="输出 token" value={data.output_tokens} />
          </Col>
        </Row>
      )}
    </Card>
  );
}
