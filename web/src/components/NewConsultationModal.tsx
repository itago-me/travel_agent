import { useMutation, useQueryClient } from "@tanstack/react-query";
import { App, Form, Input, Modal } from "antd";
import { useNavigate } from "react-router";
import { consultationApi, qk } from "../api/endpoints";

interface FormValues {
  customer_name: string;
  customer_id?: string;
  message: string;
}

export function NewConsultationModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [form] = Form.useForm<FormValues>();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { message } = App.useApp();

  const create = useMutation({
    mutationFn: (values: FormValues) =>
      consultationApi.create({
        customer_name: values.customer_name.trim(),
        message: values.message.trim(),
        customer_id: values.customer_id?.trim() || undefined,
      }),
    onSuccess: ({ id }) => {
      qc.invalidateQueries({ queryKey: qk.consultations() });
      form.resetFields();
      onClose();
      message.success("已创建,AI 会在下一轮对话中识别需求");
      navigate(`/c/${id}`);
    },
    onError: (error) => message.error((error as Error).message),
  });

  return (
    <Modal
      title="新建客户会话"
      open={open}
      okText="创建"
      onOk={() => form.submit()}
      onCancel={onClose}
      confirmLoading={create.isPending}
      destroyOnHidden
    >
      <Form<FormValues>
        form={form}
        layout="vertical"
        onFinish={(values) => create.mutate(values)}
        requiredMark="optional"
      >
        <Form.Item
          name="customer_name"
          label="客户姓名"
          rules={[{ required: true, whitespace: true, message: "请输入客户姓名" }]}
        >
          <Input placeholder="张三" autoFocus />
        </Form.Item>
        <Form.Item
          name="customer_id"
          label="客户编号"
          tooltip="外部系统的客户 ID,用于关联客户偏好。不填则按姓名生成。"
        >
          <Input placeholder="可选" />
        </Form.Item>
        <Form.Item name="message" label="客户的第一句话" rules={[{ required: true, whitespace: true, message: "请输入客户需求" }]}>
          <Input.TextArea rows={4} placeholder="想去杭州,2 人,5 月 1 日到 3 日,预算 8000" />
        </Form.Item>
      </Form>
    </Modal>
  );
}
