import { Navigate, Route, Routes } from "react-router-dom";
import { ProtectedRoute } from "./auth/ProtectedRoute";
import { AmbientBackdrop } from "./components/layout/AmbientBackdrop";
import { AppShell } from "./components/layout/AppShell";
import { AccountSecurityPage } from "./features/account/AccountSecurityPage";
import { AdminPage } from "./features/admin/AdminPage";
import { AnalyticsPage } from "./features/analytics/AnalyticsPage";
import { LoginPage } from "./features/auth/LoginPage";
import { ModelIntelligencePage } from "./features/models/ModelIntelligencePage";
import { CaseInvestigationPage } from "./features/case/CaseInvestigationPage";
import { CasesPage } from "./features/cases/CasesPage";
import { DashboardPage } from "./features/dashboard/DashboardPage";
import { NotFoundPage } from "./features/errors/NotFoundPage";
import { StatusPage } from "./features/status/StatusPage";
import { ROUTES } from "./routes";

export function App() {
  return (
    <>
      <AmbientBackdrop />
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route element={<ProtectedRoute />}>
          <Route element={<AppShell />}>
            <Route index element={<Navigate to={ROUTES.dashboard} replace />} />
            <Route path={ROUTES.dashboard} element={<DashboardPage />} />
            <Route path={ROUTES.cases} element={<CasesPage />} />
            <Route path={ROUTES.caseDetail} element={<CaseInvestigationPage />} />
            <Route path={ROUTES.intelligence} element={<AnalyticsPage />} />
            <Route path={ROUTES.models} element={<ModelIntelligencePage />} />
            <Route path={ROUTES.status} element={<StatusPage />} />
            <Route path={ROUTES.account} element={<AccountSecurityPage />} />
            <Route path={ROUTES.admin} element={<AdminPage />} />
            <Route path="*" element={<NotFoundPage />} />
          </Route>
        </Route>
      </Routes>
    </>
  );
}
