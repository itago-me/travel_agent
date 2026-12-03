import { DeleteOutlined, PlusOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { App, Button, Form, Input, Popconfirm, Space, Table, Typography } from "antd";
import { preferenceApi, qk } from "../api/endpoints";
import type { CustomerPreference } from "../api/types";
import { formatDateTime } from "../lib/format";

/**
 * 客户偏好按 customer_id 存,所有顾问共享(docs/API.md §15.2),
 * 所以文案是"客户偏好"而不是"我的备注"。
 */
export function PreferenceTable({ customerId }: { customerId: string }) {
  const qc = useQueryClient();
  const { message } = App.useApp();
  const [form] = Form.useForm<{ key: string; value: string }>();
  const key = qk.preferences(customerId);

  const { data, isPending } = useQuery({ queryKey: key, queryFn: () => preferenceApi.list(customerId) });

  const save = useMutation({
    mutationFn: ({ key: k, value }: { key: string; value: string }) =>
      preferenceApi.set(customerId, k.trim(), value.trim()),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: key });
      form.resetFields();
      message.success("已保存");
    },
    onError: (error) => message.error((error as Error).message),
  });

  const remove = useMutation({
    mutationFn: (k: string) => preferenceApi.remove(customerId, k),
    onSuccess: () => qc.invalidateQueries({ queryKey: key }),
    onError: (error) => message.error((error as Error).message),
  });

  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      <Typography.Text type="secondary">所有顾问共享,AI 规划时会参考;本轮对话中的明确需求优先于这里的偏好。</Typography.Text>
      <Table<CustomerPreference>
        size="small"
        rowKey="preference_key"
        loading={isPending}
        dataSource={data}
        pagination={false}
        locale={{ emptyText: "暂无偏好" }}
        columns={[
          { title: "项", dataIndex: "preference_key", width: 96 },
          {
            title: "值",
            dataIndex: "value",
            render: (value: unknown, row) => (
              <Typography.Text
                editable={{
                  triggerType: ["text", "icon"],
                  onChange: (next) =>
                    next.trim() &&
                    next !== String(value) &&
                    save.mutate({ key: row.preference_key, value: next }),
                }}
                title={`来源 ${row.source} · ${formatDateTime(row.updated_at)}`}
              >
                {typeof value === "string" ? value : JSON.stringify(value)}
              </Typography.Text>
            ),
          },
          {
            width: 40,
            render: (_, row) => (
              <Popconfirm title={`删除偏好"${row.preference_key}"?`} onConfirm={() => remove.mutate(row.preference_key)}>
                <Button type="text" size="small" danger icon={<DeleteOutlined />} aria-label="删除" />
              </Popconfirm>
            ),
          },
        ]}
      />
      <Form form={form} layout="inline" onFinish={(v) => save.mutate(v)} className="pref-form">
        <Form.Item name="key" rules={[{ required: true, whitespace: true, message: "" }]} className="pref-key">
          <Input placeholder="如:座位" />
        </Form.Item>
        <Form.Item name="value" rules={[{ required: true, whitespace: true, message: "" }]} className="pref-value">
          <Input placeholder="如:靠窗" />
        </Form.Item>
        <Button htmlType="submit" icon={<PlusOutlined />} loading={save.isPending} aria-label="添加" />
      </Form>
    </Space>
  );
}
