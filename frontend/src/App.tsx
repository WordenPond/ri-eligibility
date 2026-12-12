import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { BrowserRouter, Route, Routes } from 'react-router-dom';

import { AuthProvider } from './auth/AuthProvider';
import { CALLBACK_PATH, createAuthManager, type AuthManager } from './auth/oidc';
import { Layout } from './components/Layout';
import { AccountPage } from './pages/AccountPage';
import { StatusPage } from './pages/StatusPage';

function SigningIn() {
  const { t } = useTranslation();
  return <p role="status">{t('auth.signingIn')}</p>;
}

export function AppRoutes() {
  return (
    <Layout>
      <Routes>
        <Route path="/" element={<StatusPage />} />
        <Route path="/account" element={<AccountPage />} />
        <Route path={CALLBACK_PATH} element={<SigningIn />} />
      </Routes>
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
