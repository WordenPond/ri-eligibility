import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { BrowserRouter, Route, Routes } from 'react-router-dom';

import { AuthProvider } from './auth/AuthProvider';
import { CALLBACK_PATH, createAuthManager, type AuthManager } from './auth/oidc';
import { useAuth } from './auth/useAuth';
import { Layout } from './components/Layout';
import { IntakeProvider } from './intake/IntakeProvider';
import { AccountPage } from './pages/AccountPage';
import { ApplicationAnswersPage, DecisionAnswersPage } from './pages/AnswersPage';
import { DecidePage } from './pages/DecidePage';
import { DeterminationPage } from './pages/DeterminationPage';
import { HearingPage } from './pages/HearingPage';
import { NacPage } from './pages/NacPage';
import {
  ExpirationNoticePage,
  HearingNoticePage,
  MigrantReminderPage,
  MissedInterviewNoticePage,
  NoticePage,
} from './pages/NoticePage';
import { OpenApplicationPage } from './pages/OpenApplicationPage';
import { OneApplicationPage } from './pages/OneApplicationPage';
import { MyNoticePage, MyRecordsPage } from './pages/MyRecordsPage';
import { APPLY_ONLINE_PATH, ApplyOnlinePage } from './pages/ApplyOnlinePage';
import { ManagedCarePlansPage } from './pages/ManagedCarePlansPage';
import { OrganizationPage, OrganizationsPage } from './pages/OrganizationsPage';
import { UnfinishedApplicationsPage } from './pages/UnfinishedApplicationsPage';
import { PersonPage } from './pages/PersonPage';
import { SnapApplicationPage } from './pages/SnapApplicationPage';
import { StatusPage } from './pages/StatusPage';
import { AccessHistoryPage } from './pages/AccessHistoryPage';
import { SupervisorPage, WorkerEventsPage } from './pages/SupervisorPage';
import { ReportPage, ReportsPage } from './pages/ReportsPage';
import { TasksPage } from './pages/TasksPage';
import { SsiApplicationPage } from './pages/SsiApplicationPage';
import { SsiApplicationsPage } from './pages/SsiApplicationsPage';
import { SsiDecidePage } from './pages/SsiDecidePage';
import { MEDICAID_KINDS, PROGRAMS, SSI_KINDS } from './lib/ssiApplications';

function SigningIn() {
  const { t } = useTranslation();
  return <p role="status">{t('auth.signingIn')}</p>;
}

export function AppRoutes() {
  const { user } = useAuth();
  return (
    <Layout>
      {/* Keyed by user: signing out, or the idle lock, erases an application being entered. */}
      <IntakeProvider key={user?.profile.sub}>
        <Routes>
          <Route path="/" element={<StatusPage />} />
          <Route path="/account" element={<AccountPage />} />
          <Route path="/apply" element={<OneApplicationPage />} />
          <Route path="/apply/unfinished" element={<UnfinishedApplicationsPage />} />
          <Route path="/my-records" element={<MyRecordsPage />} />
          <Route path={APPLY_ONLINE_PATH} element={<ApplyOnlinePage />} />
          <Route path="/my-records/:personId" element={<MyRecordsPage />} />
          <Route path="/my-records/:personId/notices/:noticeId" element={<MyNoticePage />} />
          <Route path="/apply/unfinished/:key" element={<UnfinishedApplicationsPage />} />
          <Route path="/snap/apply" element={<SnapApplicationPage />} />
          <Route path="/snap/applications" element={<OpenApplicationPage />} />
          <Route path="/snap/applications/:applicationId" element={<DecidePage />} />
          <Route
            path="/snap/applications/:applicationId/answers"
            element={<ApplicationAnswersPage />}
          />
          {SSI_KINDS.map((kind) => (
            <Route
              key={`${kind}-apply`}
              path={PROGRAMS[kind].apply}
              element={<SsiApplicationPage key={kind} kind={kind} />}
            />
          ))}
          {MEDICAID_KINDS.flatMap((kind) => [
            <Route
              key={`${kind}-list`}
              path={PROGRAMS[kind].path}
              element={<SsiApplicationsPage key={kind} kind={kind} />}
            />,
            <Route
              key={`${kind}-decide`}
              path={`${PROGRAMS[kind].path}/:applicationId`}
              element={<SsiDecidePage key={kind} kind={kind} />}
            />,
          ])}
          <Route path="/snap/applications/:applicationId/nac" element={<NacPage />} />
          <Route
            path="/snap/applications/:applicationId/expiration-notice"
            element={<ExpirationNoticePage />}
          />
          <Route
            path="/snap/applications/:applicationId/missed-interview-notice"
            element={<MissedInterviewNoticePage />}
          />
          <Route
            path="/snap/applications/:applicationId/migrant-reminder"
            element={<MigrantReminderPage />}
          />
          <Route
            path="/determinations/:determinationId/answers/:item?"
            element={<DecisionAnswersPage />}
          />
          <Route path="/determinations/:determinationId" element={<DeterminationPage />} />
          <Route path="/hearings/:hearingId" element={<HearingPage />} />
          <Route
            path="/hearings/:hearingId/notices/scheduled"
            element={<HearingNoticePage kind="scheduled" />}
          />
          <Route
            path="/hearings/:hearingId/notices/decision"
            element={<HearingNoticePage kind="decision" />}
          />
          <Route path="/people/:personId" element={<PersonPage />} />
          <Route path="/tasks" element={<TasksPage />} />
          <Route path="/reports" element={<ReportsPage />} />
          <Route path="/reports/:report" element={<ReportPage />} />
          <Route path="/access-history" element={<AccessHistoryPage />} />
          <Route path="/access-history/:personId" element={<AccessHistoryPage />} />
          <Route path="/supervisor" element={<SupervisorPage />} />
          <Route path="/supervisor/workers/:staffId" element={<WorkerEventsPage />} />
          <Route path="/admin/organizations" element={<OrganizationsPage />} />
          <Route path="/admin/organizations/:id" element={<OrganizationPage />} />
          <Route path="/admin/managed-care-plans" element={<ManagedCarePlansPage />} />
          <Route path="/determinations/:determinationId/notice" element={<NoticePage />} />
          <Route path={CALLBACK_PATH} element={<SigningIn />} />
        </Routes>
      </IntakeProvider>
    </Layout>
  );
}

export default function App({
  queryClient = new QueryClient(),
  authManager,
}: {
  queryClient?: QueryClient;
  authManager?: AuthManager;
}) {
  const [manager] = useState(() => authManager ?? createAuthManager());
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <AuthProvider manager={manager}>
          <AppRoutes />
        </AuthProvider>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
