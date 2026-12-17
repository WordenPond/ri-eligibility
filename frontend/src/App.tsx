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
import { MspApplicationPage } from './pages/MspApplicationPage';
import { MspApplicationsPage } from './pages/MspApplicationsPage';
import { MspDecidePage } from './pages/MspDecidePage';
import { NacPage } from './pages/NacPage';
import { NoticePage } from './pages/NoticePage';
import { OpenApplicationPage } from './pages/OpenApplicationPage';
import { SnapApplicationPage } from './pages/SnapApplicationPage';
import { StatusPage } from './pages/StatusPage';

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
          <Route path="/snap/apply" element={<SnapApplicationPage />} />
          <Route path="/snap/applications" element={<OpenApplicationPage />} />
          <Route path="/snap/applications/:applicationId" element={<DecidePage />} />
          <Route
            path="/snap/applications/:applicationId/answers"
            element={<ApplicationAnswersPage />}
          />
          <Route path="/msp/apply" element={<MspApplicationPage />} />
          <Route path="/msp/applications" element={<MspApplicationsPage />} />
          <Route path="/msp/applications/:applicationId" element={<MspDecidePage />} />
          <Route path="/snap/applications/:applicationId/nac" element={<NacPage />} />
          <Route
            path="/determinations/:determinationId/answers/:item?"
            element={<DecisionAnswersPage />}
          />
          <Route path="/determinations/:determinationId" element={<DeterminationPage />} />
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
