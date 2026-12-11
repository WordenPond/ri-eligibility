import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { BrowserRouter, Route, Routes } from 'react-router-dom';

import { Layout } from './components/Layout';
import { StatusPage } from './pages/StatusPage';

export function AppRoutes() {
  return (
    <Layout>
      <Routes>
        <Route path="/" element={<StatusPage />} />
      </Routes>
    </Layout>
  );
}

export default function App({ queryClient = new QueryClient() }: { queryClient?: QueryClient }) {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <AppRoutes />
      </BrowserRouter>
    </QueryClientProvider>
  );
}
