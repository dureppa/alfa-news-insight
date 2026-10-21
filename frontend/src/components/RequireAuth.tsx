import { Navigate, Outlet, useLocation } from "react-router-dom";
import { useAuth } from "../auth";
import { Header } from "./Header";
import { PageErrorBoundary } from "./PageErrorBoundary";

export function RequireAuth() {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) {
    return <p className="status">Проверяем сессию…</p>;
  }
  if (!user) {
    return <Navigate to="/login" replace />;
  }
  return (
    <>
      <Header />
      <PageErrorBoundary key={location.pathname}>
        <Outlet />
      </PageErrorBoundary>
    </>
  );
}
