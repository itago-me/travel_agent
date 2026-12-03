/**
 * 每个后端接口一个函数。命名差异(docs/API.md §10)在这里收敛:
 * - 会话 id 统一叫 id;
 * - 消息角色统一为 user / assistant / tool。
 */
import { request, seg } from "./client";
import type {
  ChatMessage,
  ChatRole,
  ChatTurnResult,
  ConsultationDetail,
  ConsultationPage,
  ConsultationStatus,
  ConsultationUsage,
  CustomerPreference,
  ItineraryPayload,
  ItineraryVersion,
  Me,
  Metrics,
  TripRequirements,
} from "./types";

interface RawMessage {
  role?: string;
  type?: string;
  content: unknown;
}

const TYPE_TO_ROLE: Record<string, ChatRole> = { human: "user", ai: "assistant", tool: "tool" };

/** 详情接口用 role,聊天接口用 type,两种都接受。 */
export function normalizeMessage(raw: RawMessage): ChatMessage {
  const role = (raw.role as ChatRole | undefined) ?? TYPE_TO_ROLE[raw.type ?? ""] ?? "tool";
  return { role, content: typeof raw.content === "string" ? raw.content : JSON.stringify(raw.content) };
}

interface RawDetail extends Omit<ConsultationDetail, "id" | "messages"> {
  consultation_id: string;
  messages: RawMessage[];
}

export const authApi = {
  login: (username: string, password: string) =>
    request<Me>("/auth/login", { method: "POST", body: { username, password } }),
  me: () => request<Me>("/auth/me"),
  logout: () => request<null>("/auth/logout", { method: "POST" }),
};

export interface ListQuery {
  status?: ConsultationStatus;
  q?: string;
  limit?: number;
  offset?: number;
}

export const consultationApi = {
  list: (query: ListQuery) =>
    request<ConsultationPage>("/consultations", { query: { ...query } }),

  get: async (id: string): Promise<ConsultationDetail> => {
    const raw = await request<RawDetail>(`/consultations/${seg(id)}`);
    const { consultation_id, messages, ...rest } = raw;
    return { ...rest, id: consultation_id, messages: messages.map(normalizeMessage) };
  },

  create: async (body: { customer_name: string; message: string; customer_id?: string }) => {
    const raw = await request<{ consultation_id: string }>("/consultations", { method: "POST", body });
    return { id: raw.consultation_id };
  },

  update: (id: string, body: { status?: ConsultationStatus; trip_requirements?: TripRequirements }) =>
    request<{ consultation_id: string; status: ConsultationStatus }>(`/consultations/${seg(id)}`, {
      method: "PATCH",
      body,
    }),

  chat: (id: string, message: string) =>
    request<ChatTurnResult>(`/consultations/${seg(id)}/chat`, { method: "POST", body: { message } }),

  itineraries: (id: string) => request<ItineraryVersion[]>(`/consultations/${seg(id)}/itineraries`),

  selectItinerary: async (id: string, versionId: string) => {
    const raw = await request<{ version_id: string; version_number: number; payload: ItineraryPayload }>(
      `/consultations/${seg(id)}/itineraries/${seg(versionId)}/select`,
      { method: "POST" },
    );
    return { id: raw.version_id, version_number: raw.version_number, payload: raw.payload };
  },

  usage: (id: string) => request<ConsultationUsage>(`/consultations/${seg(id)}/usage`),
};

export const preferenceApi = {
  list: (customerId: string) => request<CustomerPreference[]>(`/customers/${seg(customerId)}/preferences`),
  set: (customerId: string, key: string, value: unknown) =>
    request<{ ok: true }>(`/customers/${seg(customerId)}/preferences/${seg(key)}`, {
      method: "PUT",
      body: { value, source: "web" },
    }),
  remove: (customerId: string, key: string) =>
    request<{ ok: true }>(`/customers/${seg(customerId)}/preferences/${seg(key)}`, { method: "DELETE" }),
};

export const metricsApi = {
  get: (windowMinutes?: number) => request<Metrics>("/metrics", { query: { window_minutes: windowMinutes } }),
};

/** TanStack Query 的 key 集中定义,失效时不会写错。 */
export const qk = {
  me: ["me"] as const,
  consultations: (query?: ListQuery) => (query ? (["consultations", query] as const) : (["consultations"] as const)),
  consultation: (id: string) => ["consultation", id] as const,
  itineraries: (id: string) => ["itineraries", id] as const,
  usage: (id: string) => ["usage", id] as const,
  preferences: (customerId: string) => ["preferences", customerId] as const,
  metrics: (windowMinutes?: number) => ["metrics", windowMinutes ?? "all"] as const,
};
