import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { BrowserRouter, Route, Routes } from 'react-router-dom';
import { Toaster } from 'sonner';
import { ErrorBoundary } from './components/ErrorBoundary';
import { Cost } from './pages/Cost';
import { Dashboard } from './pages/Dashboard';
import { Quality } from './pages/Quality';
import { RunDetail } from './pages/RunDetail';
import { Runs } from './pages/Runs';
import { Workspaces } from './pages/Workspaces';
import { AppShell } from './mobile/AppShell';
import { NewSessionProvider } from './session/NewSessionProvider';
import { Workspace } from './workspace/Workspace';

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } },
});

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <NewSessionProvider>
          <AppShell>
            <ErrorBoundary>
              <Routes>
                <Route path="/" element={<Workspace />} />
                <Route path="/workspaces" element={<Workspaces />} />
                <Route path="/runs" element={<Runs />} />
                <Route path="/runs/:id" element={<RunDetail />} />
                <Route path="/quality" element={<Quality />} />
                <Route path="/cost" element={<Cost />} />
                <Route path="/dashboard" element={<Dashboard />} />
              </Routes>
            </ErrorBoundary>
          </AppShell>
        </NewSessionProvider>
      </BrowserRouter>
      <Toaster position="bottom-right" richColors closeButton />
    </QueryClientProvider>
  );
}
