import { LockOutlined, UserOutlined } from "@ant-design/icons";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Card, Form, Input, Typography } from "antd";
import { useEffect, useState } from "react";
import { Navigate, useLocation, useNavigate } from "react-router";
import { ApiError } from "../api/client";
import { authApi, qk } from "../api/endpoints";
import { useMe } from "../hooks/useMe";

interface LoginForm {
  username: string;
  password: string;
}

export function LoginPage() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const location = useLocation();
  const from = (location.state as { from?: string } | null)?.from ?? "/";
  const { data: me } = useMe();
  // 429 限速倒计时:按钮禁用到 Retry-After 秒后
  const [lockedFor, setLockedFor] = useState(0);

  useEffect(() => {
    if (lockedFor <= 0) return;
    const timer = setTimeout(() => setLockedFor((s) => s - 1), 1000);
    return () => clearTimeout(timer);
  }, [lockedFor]);

  const login = useMutation({
    mutationFn: ({ username, password }: LoginForm) => authApi.login(username.trim(), password),
    onSuccess: (user) => {
      qc.setQueryData(qk.me, user);
      navigate(from, { replace: true });
    },
    onError: (error) => {
      if (error instanceof ApiError && error.status === 429 && error.retryAfter) setLockedFor(error.retryAfter);
    },
  });

  if (me) return <Navigate to={from} replace />;

  return (
    <div className="login-screen">
      <Card className="login-card" variant="borderless">
        <Typography.Title level={3} style={{ marginBottom: 4 }}>
          旅行顾问工作台
        </Typography.Title>
        <Typography.Paragraph type="secondary">请使用顾问账号登录</Typography.Paragraph>

        {login.error && (
          <Alert type="error" showIcon style={{ marginBottom: 16 }} message={(login.error as Error).message} />
        )}

        <Form<LoginForm> layout="vertical" onFinish={(values) => login.mutate(values)} requiredMark={false}>
          <Form.Item name="username" label="用户名" rules={[{ required: true, message: "请输入用户名" }]}>
            <Input prefix={<UserOutlined />} autoComplete="username" autoFocus size="large" />
          </Form.Item>
          <Form.Item name="password" label="密码" rules={[{ required: true, message: "请输入密码" }]}>
            <Input.Password prefix={<LockOutlined />} autoComplete="current-password" size="large" />
          </Form.Item>
          <Button
            type="primary"
            htmlType="submit"
            block
            size="large"
            loading={login.isPending}
            disabled={lockedFor > 0}
          >
            {lockedFor > 0 ? `请 ${lockedFor} 秒后重试` : "登录"}
          </Button>
        </Form>
      </Card>
    </div>
  );
}
