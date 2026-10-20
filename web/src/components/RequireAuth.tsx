import { Navigate, Outlet } from "react-router-dom";
import { useAuth } from "../auth";

export function RequireAuth() {
  const { user, loading } = useAuth();
  if (loading) {
    return <p className="status">Проверяем сессию…</p>;
  }
  if (!user) {
    return <Navigate to="/login" replace />;
  }
  return <Outlet />;
}
