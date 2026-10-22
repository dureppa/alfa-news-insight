import { Navigate, Outlet, Route, Routes, useLocation } from "react-router-dom";
import { Header } from "./components/Header";
import { PageErrorBoundary } from "./components/PageErrorBoundary";
import { ServicePrompt } from "./components/ServicePrompt";
import { CatSpinner } from "./components/CatSpinner";
import { RetryNotice } from "./components/RetryNotice";
import { BankHomePage } from "./pages/BankHomePage";
import { HomePage } from "./pages/HomePage";
import { InsightPage } from "./pages/InsightPage";
import { InsightRequestPage } from "./pages/InsightRequestPage";
import { SourcePage } from "./pages/SourcePage";
import { VisitsPage } from "./pages/VisitsPage";
import { WelcomePage } from "./pages/WelcomePage";
import { MarksProvider } from "./marks";
import { ProfileProvider, useProfile } from "./profile";
import { copy } from "./copy";

function AppShell() {
  const location = useLocation();
  return (
    <>
      <Header />
      <ServicePrompt />
      <PageErrorBoundary key={location.pathname}>
        <Outlet />
      </PageErrorBoundary>
    </>
  );
}

function RequireProfile() {
  const state = useProfile();
  if (state.status === "loading") return <CatSpinner label={copy.profileOpening} />;
  if (state.status === "error") {
    return <RetryNotice message={state.message} onRetry={state.reloadProfile} />;
  }
  if (state.status === "anonymous") return <Navigate to="/welcome" replace />;
  return <Outlet />;
}

export function App() {
  return (
    <ProfileProvider>
      <MarksProvider>
        <Routes>
          <Route path="/" element={<BankHomePage />} />
          <Route path="/welcome" element={<WelcomePage />} />
          <Route element={<RequireProfile />}>
            <Route element={<AppShell />}>
              <Route path="/home" element={<HomePage />} />
              <Route path="/history" element={<VisitsPage kind="history" />} />
              <Route path="/favorites" element={<VisitsPage kind="favorites" />} />
              <Route path="/insights/:insightId/request" element={<InsightRequestPage />} />
              <Route path="/insights/:insightId" element={<InsightPage />} />
              <Route path="/sources/:sourceId" element={<SourcePage />} />
            </Route>
          </Route>
          <Route path="*" element={<Navigate to="/home" replace />} />
        </Routes>
      </MarksProvider>
    </ProfileProvider>
  );
}
