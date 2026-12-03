/**
 * 页面使用的数据类型。
 *
 * 接口字段命名不统一(docs/API.md §10),这里定义的是归一化之后的形状,
 * 页面代码只认这一套。原始字段到这些类型的转换在 api/endpoints.ts 里完成。
 *
 * 也可以运行 `npm run gen:api` 从 /openapi.json 生成原始类型;但后端多数
 * 端点声明的返回值是 dict[str, Any],生成出来大多是 unknown,所以手写为主。
 */

export type Role = "CONSULTANT" | "ADMIN";
export type ConsultationStatus = "OPEN" | "CLOSED";

export interface Me {
  id: string;
  username: string;
  display_name: string;
  role: Role;
  is_active: boolean;
}

export interface ConsultationSummary {
  id: string;
  consultant_id: string;
  created_by: string;
  customer_id: string;
  customer_name: string;
  status: ConsultationStatus;
  created_at: string;
  updated_at: string;
  consultant_name: string;
}

export interface ConsultationPage {
  items: ConsultationSummary[];
  total: number;
  limit: number;
  offset: number;
}

/** 需求由模型从对话中逐步抽取,任何字段都可能缺失。 */
export interface TripRequirements {
  origin?: string;
  destination?: string;
  start_date?: string;
  end_date?: string;
  traveler_count?: number;
  budget?: number;
  [key: string]: unknown;
}

export type ChatRole = "user" | "assistant" | "tool";

export interface ChatMessage {
  role: ChatRole;
  content: string;
}

export interface ConsultationDetail {
  id: string;
  thread_id: string;
  customer_id: string;
  customer_name: string;
  status: ConsultationStatus;
  trip_requirements: TripRequirements;
  planning_constraints: Record<string, unknown>;
  messages: ChatMessage[];
  created_at: string;
  updated_at: string;
}

export interface TokenUsage {
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  reported?: boolean;
}

/** 一轮对话的结果,同步 /chat 与流式 done 事件共用。status 是本轮状态,不是会话状态。 */
export interface ChatTurnResult {
  consultation_id: string;
  thread_id: string;
  status: string;
  answer: string;
  tool_calls: string[];
  usage?: TokenUsage;
  itinerary_version_id?: string;
  itinerary_version?: number;
}

// --- 方案版本:字段来自 providers.py 的 *Option 模型(model_dump(mode="json")) ---

export type TransportMode = "train" | "flight" | "bus";

export interface TransportOption {
  provider: string;
  option_id: string;
  mode: TransportMode;
  origin: string;
  destination: string;
  departure_date: string;
  departure_time: string;
  arrival_time: string;
  duration_minutes: number;
  total_price: number;
  vehicle_type?: string | null;
  carrier?: string | null;
  service_number?: string | null;
  seat_class?: string | null;
  booking_url?: string | null;
}

export interface HotelOption {
  provider: string;
  option_id: string;
  hotel_id?: string | null;
  name: string;
  city: string;
  address?: string | null;
  brand_name?: string | null;
  hotel_type?: string | null;
  price_per_night?: number | null;
  currency?: string | null;
  rating?: number | null;
  available_rooms?: number | null;
  image_url?: string | null;
  detail_url?: string | null;
  nearby_poi?: string | null;
}

export interface AttractionOption {
  provider: string;
  option_id: string;
  name: string;
  city: string;
  visit_date: string;
  address?: string | null;
  duration_minutes?: number | null;
  ticket_price?: number | null;
  currency?: string | null;
  ticket_name?: string | null;
  free_status?: string | null;
  image_url?: string | null;
  booking_url?: string | null;
}

export interface SearchObservation<T> {
  provider: string;
  options: T[];
}

/** service._estimate_budget 的返回;信息不足时整个字段不存在,不要自己估算。 */
export interface ItineraryBudget {
  transport_total: number;
  hotel_total: number;
  attractions_total: number;
  total: number;
  budget_limit: number | null;
  within_budget: boolean;
  nights: number;
  traveler_count: number;
}

/** service._record_itinerary_version 写入的 payload。 */
export interface ItineraryPayload {
  transport_option_id: string | null;
  hotel_option_id: string | null;
  attraction_option_ids: string[];
  observations: {
    search_transport_options?: SearchObservation<TransportOption>;
    search_hotel_options?: SearchObservation<HotelOption>;
    search_attractions?: SearchObservation<AttractionOption>;
  };
  budget?: ItineraryBudget;
}

export interface ItineraryVersion {
  id: string;
  version_number: number;
  payload: ItineraryPayload;
  created_at: string;
  selected: boolean;
}

export interface ConsultationUsage {
  consultation_id: string;
  turns: number;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
}

export interface CustomerPreference {
  customer_id: string;
  preference_key: string;
  value: unknown;
  source: string;
  created_at: string;
  updated_at: string;
}

export interface Percentiles {
  count: number;
  p50: number;
  p95: number;
  p99: number;
  max: number;
}

export interface Metrics {
  turns: {
    total: number;
    completed: number;
    stopped: Record<string, number>;
    failed: number;
    error_rate: number;
  };
  latency_ms: Percentiles;
  tokens: { input: number; output: number; total: number; per_turn: number };
  tools: { calls_total: number; per_turn: number };
  since: string | null;
}
