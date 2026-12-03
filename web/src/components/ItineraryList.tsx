import { CheckCircleFilled, EnvironmentOutlined, HomeOutlined, StarFilled } from "@ant-design/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App, Button, Card, Empty, Progress, Skeleton, Space, Tag, Typography } from "antd";
import { consultationApi, qk } from "../api/endpoints";
import type {
  AttractionOption,
  HotelOption,
  ItineraryBudget,
  ItineraryPayload,
  ItineraryVersion,
  TransportOption,
} from "../api/types";
import { formatClock, formatDateTime, formatDuration, formatMoney, TRANSPORT_MODE_LABEL } from "../lib/format";

/** payload 里只存选中项的 option_id,完整信息要去 observations 里找。 */
function pick<T extends { option_id: string }>(options: T[] | undefined, id: string | null | undefined): T | undefined {
  if (!options || !id) return undefined;
  return options.find((o) => o.option_id === id);
}

function resolve(payload: ItineraryPayload) {
  const obs = payload.observations ?? {};
  const attractionOptions = obs.search_attractions?.options ?? [];
  const attractionIds = new Set(payload.attraction_option_ids ?? []);
  return {
    transport: pick(obs.search_transport_options?.options, payload.transport_option_id),
    hotel: pick(obs.search_hotel_options?.options, payload.hotel_option_id),
    attractions: attractionOptions.filter((a) => attractionIds.has(a.option_id)),
  };
}

export function ItineraryList({ consultationId, versions }: { consultationId: string; versions?: ItineraryVersion[] }) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const select = useMutation({
    mutationFn: (versionId: string) => consultationApi.selectItinerary(consultationId, versionId),
    onSuccess: (v) => {
      qc.invalidateQueries({ queryKey: qk.itineraries(consultationId) });
      message.success(`已确认方案 V${v.version_number}`);
    },
    onError: (error) => message.error((error as Error).message),
  });

  if (!versions) return <Skeleton active />;
  if (versions.length === 0) {
    return (
      <Empty
        image={Empty.PRESENTED_IMAGE_SIMPLE}
        description="还没有方案。AI 同时查到交通和酒店后,会自动生成一个版本。"
      />
    );
  }

  // 最新的版本在上
  const ordered = [...versions].sort((a, b) => b.version_number - a.version_number);

  return (
    <Space direction="vertical" size={12} style={{ width: "100%" }}>
      {ordered.map((version) => (
        <VersionCard
          key={version.id}
          version={version}
          selecting={select.isPending && select.variables === version.id}
          onSelect={() => select.mutate(version.id)}
        />
      ))}
    </Space>
  );
}

function VersionCard({
  version,
  selecting,
  onSelect,
}: {
  version: ItineraryVersion;
  selecting: boolean;
  onSelect: () => void;
}) {
  const { transport, hotel, attractions } = resolve(version.payload);

  return (
    <Card
      size="small"
      className={`version-card${version.selected ? " selected" : ""}`}
      title={
        <Space>
          <span>方案 V{version.version_number}</span>
          {version.selected && (
            <Tag icon={<CheckCircleFilled />} color="success">
              已确认
            </Tag>
          )}
        </Space>
      }
      extra={<Typography.Text type="secondary">{formatDateTime(version.created_at)}</Typography.Text>}
    >
      {transport && <TransportBlock option={transport} />}
      {hotel && <HotelBlock option={hotel} nights={version.payload.budget?.nights} />}
      {attractions.length > 0 && <AttractionBlock options={attractions} />}
      <BudgetBlock budget={version.payload.budget} />

      {!version.selected && (
        <Button type="primary" ghost block onClick={onSelect} loading={selecting} style={{ marginTop: 12 }}>
          确认此方案
        </Button>
      )}
    </Card>
  );
}

function TransportBlock({ option }: { option: TransportOption }) {
  const title =
    [option.carrier, option.service_number].filter(Boolean).join(" ") ||
    TRANSPORT_MODE_LABEL[option.mode] ||
    option.mode;
  return (
    <div className="option-block">
      <div className="option-kind">
        <Tag color="blue">{TRANSPORT_MODE_LABEL[option.mode] ?? option.mode}</Tag>
        <Typography.Text strong>{title}</Typography.Text>
        <span className="option-price">{formatMoney(option.total_price)}</span>
      </div>
      <div className="transport-line">
        <div>
          <div className="clock">{formatClock(option.departure_time)}</div>
          <div className="place">{option.origin}</div>
        </div>
        <div className="transport-mid">
          <span>{formatDuration(option.duration_minutes)}</span>
          <div className="arrow" />
          <span>{option.departure_date}</span>
        </div>
        <div style={{ textAlign: "right" }}>
          <div className="clock">{formatClock(option.arrival_time)}</div>
          <div className="place">{option.destination}</div>
        </div>
      </div>
      {option.seat_class && <Typography.Text type="secondary">{option.seat_class}</Typography.Text>}
    </div>
  );
}

function HotelBlock({ option, nights }: { option: HotelOption; nights?: number }) {
  return (
    <div className="option-block">
      <div className="option-kind">
        <Tag color="purple" icon={<HomeOutlined />}>
          酒店
        </Tag>
        <Typography.Text strong ellipsis style={{ flex: 1 }}>
          {option.name}
        </Typography.Text>
        <span className="option-price">
          {formatMoney(option.price_per_night)}
          <small>/晚</small>
        </span>
      </div>
      <Space size={8} wrap className="option-meta">
        {option.rating != null && (
          <span>
            <StarFilled style={{ color: "#f59e0b" }} /> {option.rating.toFixed(1)}
          </span>
        )}
        {option.brand_name && <span>{option.brand_name}</span>}
        {nights != null && <span>{nights} 晚</span>}
      </Space>
      {option.address && (
        <Typography.Text type="secondary" className="option-address">
          <EnvironmentOutlined /> {option.address}
        </Typography.Text>
      )}
    </div>
  );
}

function AttractionBlock({ options }: { options: AttractionOption[] }) {
  return (
    <div className="option-block">
      <div className="option-kind">
        <Tag color="orange">景点</Tag>
        <Typography.Text strong>{options.length} 个</Typography.Text>
      </div>
      <ul className="attraction-list">
        {options.map((a) => (
          <li key={a.option_id}>
            <span>{a.name}</span>
            <span className="muted">
              {a.visit_date} · {a.ticket_price ? formatMoney(a.ticket_price) : a.free_status || "免费"}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** 预算只展示后端算好的数;缺失时明确说明,不在前端估算(版本金额会用于核对审批)。 */
function BudgetBlock({ budget }: { budget?: ItineraryBudget }) {
  if (!budget) {
    return (
      <Typography.Text type="secondary" className="budget-missing">
        日期或价格信息不足,暂未计算总价
      </Typography.Text>
    );
  }
  const limit = budget.budget_limit;
  const percent = limit ? Math.min(100, Math.round((budget.total / limit) * 100)) : undefined;

  return (
    <div className="budget">
      <div className="budget-total">
        <span>预估总价</span>
        <strong>{formatMoney(budget.total)}</strong>
      </div>
      {limit != null && (
        <>
          <Progress
            percent={percent}
            showInfo={false}
            status={budget.within_budget ? "normal" : "exception"}
            size="small"
          />
          <div className="budget-limit">
            预算 {formatMoney(limit)} ·{" "}
            {budget.within_budget ? (
              <span className="ok">剩余 {formatMoney(limit - budget.total)}</span>
            ) : (
              <span className="over">超出 {formatMoney(budget.total - limit)}</span>
            )}
          </div>
        </>
      )}
      <div className="budget-breakdown">
        <span>交通 {formatMoney(budget.transport_total)}</span>
        <span>住宿 {formatMoney(budget.hotel_total)}</span>
        <span>门票 {formatMoney(budget.attractions_total)}</span>
      </div>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        {budget.traveler_count} 人 · {budget.nights} 晚
      </Typography.Text>
    </div>
  );
}
