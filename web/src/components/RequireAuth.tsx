import { Spin } from "antd";
import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router";
import { useMe } from "../hooks/useMe";

/** 页面加载先调 /auth/me:成功进工作台,401(或被全局置空)去登录。 */
export function RequireAuth({ children }: { children: ReactNode }) {
  const { data: me, isPending, isError } = useMe();
  const location = useLocation();

  if (isPending) {
    return (
      <div className="center-screen">
        <Spin size="large" />
      </div>
    );
  }
  if (isError || !me) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }
  return <>{children}</>;
}
