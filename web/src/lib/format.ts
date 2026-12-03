import dayjs from "dayjs";
import relativeTime from "dayjs/plugin/relativeTime";
import "dayjs/locale/zh-cn";

dayjs.extend(relativeTime);
dayjs.locale("zh-cn");

/** 后端时间是带时区的 ISO 8601,按本地时区展示。 */
export const formatDateTime = (iso: string) => dayjs(iso).format("YYYY-MM-DD HH:mm");
export const fromNow = (iso: string) => dayjs(iso).fromNow();

const yuan = new Intl.NumberFormat("zh-CN", { style: "currency", currency: "CNY", maximumFractionDigits: 0 });
export const formatMoney = (value: number | null | undefined) => (value == null ? "—" : yuan.format(value));

export const formatNumber = (value: number) => value.toLocaleString("zh-CN");

export function formatDuration(minutes: number | null | undefined): string {
  if (!minutes) return "—";
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return h ? `${h}小时${m ? `${m}分` : ""}` : `${m}分钟`;
}

/** "08:30:00" → "08:30" */
export const formatClock = (time: string) => time.slice(0, 5);

/** 流式 tool 事件里的工具名 → 给顾问看的提示。未知工具原样显示。 */
const TOOL_HINTS: Record<string, string> = {
  search_transport_options: "正在查询交通…",
  search_hotel_options: "正在查询酒店…",
  search_attractions: "正在查询景点…",
  create_mock_booking: "正在准备预订…",
  cancel_mock_booking: "正在准备取消预订…",
};
export const toolHint = (name: string) => TOOL_HINTS[name] ?? `正在调用 ${name}…`;

export const TRANSPORT_MODE_LABEL: Record<string, string> = { train: "火车", flight: "飞机", bus: "大巴" };

/** 需求卡片固定展示的字段;其余字段放在"其他"里。 */
export const REQUIREMENT_FIELDS = [
  { key: "origin", label: "出发地" },
  { key: "destination", label: "目的地" },
  { key: "start_date", label: "出发日期" },
  { key: "end_date", label: "返回日期" },
  { key: "traveler_count", label: "出行人数" },
  { key: "budget", label: "预算" },
] as const;

export function formatRequirement(key: string, value: unknown): string {
  if (value === undefined || value === null || value === "") return "";
  if (key === "budget" && typeof value === "number") return formatMoney(value);
  if (key === "traveler_count") return `${value} 人`;
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}
