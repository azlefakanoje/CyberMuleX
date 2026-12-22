import { Navigate, Route, Routes } from "react-router-dom";
import { ProtectedRoute } from "./auth/ProtectedRoute";
import { AmbientBackdrop } from "./components/layout/AmbientBackdrop";
import { AppShell } from "./components/layout/AppShell";
import { LoginPage } from "./features/auth/LoginPage";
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
            <Route path={ROUTES.status} element={<StatusPage />} />
            <Route path="*" element={<NotFoundPage />} />
          </Route>
        </Route>
      </Routes>
    </>
  );
}
