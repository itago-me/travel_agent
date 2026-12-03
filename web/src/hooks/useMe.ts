import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router";
import { authApi, qk } from "../api/endpoints";

/** 当前登录顾问。401 不重试,由 RequireAuth 跳登录。 */
export function useMe() {
  return useQuery({ queryKey: qk.me, queryFn: authApi.me, staleTime: 5 * 60_000 });
}

export function useLogout() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  return useMutation({
    mutationFn: authApi.logout,
    onSettled: () => {
      // 会话已作废:清掉所有缓存,避免下一个登录的人看到上一个人的数据
      qc.clear();
      navigate("/login", { replace: true });
    },
  });
}
