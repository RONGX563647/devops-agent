import type { ReactNode } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { BrowserRouter, Route, Routes } from 'react-router-dom';
import { ErrorBoundary } from './components/ErrorBoundary';
import { Toaster } from './components/Toast';
import { Standalone } from './layout/Standalone';
import { Cost } from './pages/Cost';
import { Dashboard } from './pages/Dashboard';
import { Quality } from './pages/Quality';
import { RunDetail } from './pages/RunDetail';
import { Runs } from './pages/Runs';
import { Workspaces } from './pages/Workspaces';
import { Workspace } from './workspace/Workspace';

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } },
});

/** 跨会话的观测页都套 Standalone：否则标题贴边、也没有回工作台的路。
 * /workspaces 自带完整外壳（左栏 + 详情），不能再套一层。 */
function page(node: ReactNode) {
  return <Standalone>{node}</Standalone>;
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <ErrorBoundary>
          <Routes>
            <Route path="/" element={<Workspace />} />
            <Route path="/workspaces" element={<Workspaces />} />
            <Route path="/runs" element={page(<Runs />)} />
            <Route path="/runs/:id" element={page(<RunDetail />)} />
            <Route path="/quality" element={page(<Quality />)} />
            <Route path="/cost" element={page(<Cost />)} />
            <Route path="/dashboard" element={page(<Dashboard />)} />
          </Routes>
          <Toaster />
        </ErrorBoundary>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
