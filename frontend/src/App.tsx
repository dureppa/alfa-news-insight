import { useEffect } from "react";
import { Navigate, Outlet, Route, Routes, useLocation } from "react-router-dom";
import { Header } from "./components/Header";
import { NotesProvider } from "./components/NotesDrawer";
import { SideMenu, SideMenuProvider } from "./components/SideMenu";
import { PageErrorBoundary } from "./components/PageErrorBoundary";
import { ServicePrompt } from "./components/ServicePrompt";
import { SideNotice } from "./components/SideNotice";
import { CatSpinner } from "./components/CatSpinner";
import { RetryNotice } from "./components/RetryNotice";
import { BankHomePage } from "./pages/BankHomePage";
import { GroupsPage } from "./pages/GroupsPage";
import { HomePage } from "./pages/HomePage";
import { InsightPage } from "./pages/InsightPage";
import { InsightRequestPage } from "./pages/InsightRequestPage";
import { NotesPage } from "./pages/NotesPage";
import { SourcePage } from "./pages/SourcePage";
import { VisitsPage } from "./pages/VisitsPage";
import { WelcomePage } from "./pages/WelcomePage";
import { MarksProvider } from "./marks";
import { ProfileProvider, useProfile } from "./profile";
import { copy } from "./copy";

function AppShell() {
  const location = useLocation();
  useEffect(() => {
    const header = document.querySelector(".topbar");
    if (!(header instanceof HTMLElement)) return;
    const apply = () => {
      document.documentElement.style.setProperty("--topbar-height", `${header.offsetHeight}px`);
    };
    apply();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(apply);
    observer.observe(header);
    return () => observer.disconnect();
  }, []);
  return (
    <SideMenuProvider>
      <NotesProvider>
        <Header />
        <div className="app-frame">
          <SideMenu />
          <div className="app-main">
            <ServicePrompt />
            <SideNotice />
            <PageErrorBoundary key={location.pathname}>
              <Outlet />
            </PageErrorBoundary>
          </div>
        </div>
      </NotesProvider>
    </SideMenuProvider>
  );
}

function RequireProfile() {
  const state = useProfile();
  if (state.status === "loading") return <CatSpinner label={copy.profileOpening} />;
  if (state.status === "error") {
    return <RetryNotice message={state.message} onRetry={state.reloadProfile} />;
  }
  if (state.status === "anonymous") return <Navigate to="/" replace />;
  return <Outlet />;
}

export function App() {
  return (
    <ProfileProvider>
      <MarksProvider>
        <Routes>
          <Route path="/" element={<WelcomePage />} />
          <Route path="/welcome" element={<Navigate to="/" replace />} />
          <Route element={<RequireProfile />}>
            <Route path="/business" element={<BankHomePage />} />
            <Route element={<AppShell />}>
              <Route path="/home" element={<HomePage />} />
              <Route path="/history" element={<VisitsPage kind="history" />} />
              <Route path="/favorites" element={<VisitsPage kind="favorites" />} />
              <Route path="/notes" element={<NotesPage />} />
              <Route path="/groups/:groupId?" element={<GroupsPage />} />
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
