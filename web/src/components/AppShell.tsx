import { BarChartOutlined, LogoutOutlined, UserOutlined } from "@ant-design/icons";
import { Avatar, Button, Dropdown, Layout, Tag, Typography } from "antd";
import { Link, Outlet, useLocation } from "react-router";
import { useLogout, useMe } from "../hooks/useMe";
import { ConsultationList } from "./ConsultationList";

/**
 * 工作台外壳:顶栏 + 左侧客户列表 + 右侧路由内容。
 * 列表常驻,切换客户时不会丢失搜索和分页状态。
 */
export function AppShell() {
  const { data: me } = useMe();
  const logout = useLogout();
  const location = useLocation();
  const isAdmin = me?.role === "ADMIN";
  const onMetrics = location.pathname.startsWith("/admin");

  return (
    <Layout className="shell">
      <Layout.Header className="shell-header">
        <Link to="/" className="brand">
          旅行顾问工作台
        </Link>
        <div className="header-actions">
          {isAdmin && (
            <Link to="/admin/metrics">
              <Button type={onMetrics ? "primary" : "text"} icon={<BarChartOutlined />}>
                运行指标
              </Button>
            </Link>
          )}
          <Dropdown
            menu={{
              items: [{ key: "logout", icon: <LogoutOutlined />, label: "退出登录", danger: true }],
              onClick: () => logout.mutate(),
            }}
          >
            <Button type="text" className="user-chip">
              <Avatar size="small" icon={<UserOutlined />} />
              <Typography.Text>{me?.display_name}</Typography.Text>
              {isAdmin && <Tag color="gold">管理员</Tag>}
            </Button>
          </Dropdown>
        </div>
      </Layout.Header>
      <Layout className="shell-body">
        {!onMetrics && (
          <Layout.Sider width={300} className="shell-sider" theme="light">
            <ConsultationList isAdmin={isAdmin} />
          </Layout.Sider>
        )}
        <Layout.Content className="shell-content">
          <Outlet />
        </Layout.Content>
      </Layout>
    </Layout>
  );
}
