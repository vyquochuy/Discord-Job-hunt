import React, { useState, useEffect, useCallback } from 'react';
import { RotateCcw } from 'lucide-react';
import { ToastProvider, useToast } from './context/ToastContext';
import { AuthProvider } from './context/AuthContext';
import { AppShell } from './components/layout/AppShell';
import { ViewType } from './components/layout/Sidebar';

// Pages
import { DashboardPage } from './pages/DashboardPage';
import { JobsPage } from './pages/JobsPage';
import { RecommendationsPage } from './pages/RecommendationsPage';
import { ResumePage } from './pages/ResumePage';
import { ApplicationsPage } from './pages/ApplicationsPage';
import { ProfilePage } from './pages/ProfilePage';
import { SystemPage } from './pages/SystemPage';
import { MarketPage } from './pages/MarketPage';

// Modals
import { JobDetailModal } from './components/jobs/JobDetailModal';
import { JobScannerModal } from './components/jobs/JobScannerModal';
import { ManualIngestModal } from './components/jobs/ManualIngestModal';

// APIs
import * as resumeApi from './api/resume.api';
import * as applicationsApi from './api/applications.api';
import { extractErrorMessage } from './api/client';

class ErrorBoundary extends React.Component<{ children: React.ReactNode }, { hasError: boolean; error: Error | null }> {
  state: { hasError: boolean; error: Error | null } = { hasError: false, error: null };

  static getDerivedStateFromError(error: Error) {
    return { hasError: true, error };
  }

  componentDidCatch(error: Error, errorInfo: React.ErrorInfo) {
    // eslint-disable-next-line no-console
    console.error('[JobHunt ErrorBoundary]', error, errorInfo);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="flex flex-col items-center justify-center py-20 text-center space-y-4 bg-surface border border-border rounded-lg shadow-card p-8">
          <h2 className="text-lg font-semibold text-text-primary">Có lỗi không mong muốn xảy ra</h2>
          <p className="text-sm text-text-secondary max-w-xs">{this.state.error?.message || 'Không chi tiết lỗi'}</p>
          <button
            onClick={() => window.location.reload()}
            className="inline-flex items-center gap-2 px-4 py-2 bg-primary text-white rounded-md text-sm hover:bg-primary/90 transition-colors"
          >
            <RotateCcw className="w-4 h-4" /> Tải lại trang
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}

const parseInitialRoute = (): { view: ViewType; resumeId: string | null; jobId: string | null } => {
  const path = window.location.pathname.toLowerCase();
  const searchParams = new URLSearchParams(window.location.search);
  const jobId = searchParams.get('job');

  if (path.startsWith('/jobs')) return { view: 'jobs', resumeId: null, jobId };
  if (path.startsWith('/recommendations')) return { view: 'recommendations', resumeId: null, jobId };
  if (path.startsWith('/resume')) {
    const parts = path.split('/').filter(Boolean);
    const resumeId = parts.length > 1 ? parts[1] : null;
    return { view: 'resume', resumeId, jobId };
  }
  if (path.startsWith('/applications')) return { view: 'applications', resumeId: null, jobId };
  if (path.startsWith('/profile')) return { view: 'profile', resumeId: null, jobId };
  if (path.startsWith('/system')) return { view: 'system', resumeId: null, jobId };
  if (path.startsWith('/market')) return { view: 'market', resumeId: null, jobId };
  return { view: 'dashboard', resumeId: null, jobId };
};

const AppContent: React.FC = () => {
  const { showToast } = useToast();

  const [activeView, setActiveView] = useState<ViewType>(() => parseInitialRoute().view);
  const [selectedResumeId, setSelectedResumeId] = useState<string | null>(() => parseInitialRoute().resumeId);

  // Global modals state
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const [jobDetailOpen, setJobDetailOpen] = useState(false);
  const [scannerOpen, setScannerOpen] = useState(false);
  const [manualIngestOpen, setManualIngestOpen] = useState(false);
  const [dataRevision, setDataRevision] = useState(0);

  // Initialize route on mount
  useEffect(() => {
    const { view, resumeId, jobId } = parseInitialRoute();
    setActiveView(view);
    if (resumeId) setSelectedResumeId(resumeId);
    if (jobId) {
      setSelectedJobId(jobId);
      setJobDetailOpen(true);
    }

    const handlePopState = () => {
      const current = parseInitialRoute();
      setActiveView(current.view);
      setSelectedResumeId(current.resumeId);
      if (current.jobId) {
        setSelectedJobId(current.jobId);
        setJobDetailOpen(true);
      }
    };

    window.addEventListener('popstate', handlePopState);
    return () => window.removeEventListener('popstate', handlePopState);
  }, []);

  const navigateTo = useCallback((view: ViewType, options?: { resumeId?: string | null }) => {
    setActiveView(view);
    if (options?.resumeId !== undefined) {
      setSelectedResumeId(options.resumeId);
    }

    let url = `/${view === 'dashboard' ? '' : view}`;
    if (view === 'resume' && options?.resumeId) {
      url = `/resume/${options.resumeId}`;
    }

    window.history.pushState(null, '', url || '/');
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }, []);

  // Modal handlers
  const handleOpenJobDetail = useCallback((jobId: string) => {
    setSelectedJobId(jobId);
    setJobDetailOpen(true);
  }, []);

  const handleCloseJobDetail = useCallback((open: boolean) => {
    setJobDetailOpen(open);
    if (!open) {
      setSelectedJobId(null);
    }
  }, []);

  const handleTailorResume = useCallback(
    async (jobId: string) => {
      try {
        showToast('Đang khởi tạo hồ sơ ứng tuyển từ tin tuyển dụng...', 'info');
        const tailored = await resumeApi.createTailoredResume(jobId);
        showToast('Khởi tạo hồ sơ thành công! Đang chuyển tới Workspace.', 'success');
        setJobDetailOpen(false);
        navigateTo('resume', { resumeId: tailored.id });
      } catch (err: unknown) {
        showToast(`Không thể tạo hồ sơ: ${extractErrorMessage(err)}`, 'error');
      }
    },
    [navigateTo, showToast]
  );

  const handleApplyJob = useCallback(
    async (jobId: string) => {
      try {
        await applicationsApi.submitApplication(jobId, {
          channel: 'MANUAL',
          simulate_only: true,
        });
        showToast('Đã lưu đơn ứng tuyển vào danh sách theo dõi!', 'success');
        setJobDetailOpen(false);
        navigateTo('applications');
      } catch (err: unknown) {
        showToast(`Không thể lưu đơn nộp: ${extractErrorMessage(err)}`, 'error');
      }
    },
    [navigateTo, showToast]
  );

  return (
    <AppShell activeView={activeView} onNavigate={navigateTo}>
      {activeView === 'dashboard' && (
        <DashboardPage
          refreshKey={dataRevision}
          onNavigate={navigateTo}
          onOpenJobDetail={handleOpenJobDetail}
          onOpenScanner={() => setScannerOpen(true)}
          onOpenManualIngest={() => setManualIngestOpen(true)}
        />
      )}

      {activeView === 'jobs' && (
        <JobsPage
          refreshKey={dataRevision}
          onOpenJobDetail={handleOpenJobDetail}
          onOpenManualIngest={() => setManualIngestOpen(true)}
          onOpenScanner={() => setScannerOpen(true)}
        />
      )}

      {activeView === 'recommendations' && (
        <RecommendationsPage
          onOpenJobDetail={handleOpenJobDetail}
          onOpenScanner={() => setScannerOpen(true)}
          onNavigateToProfile={() => navigateTo('profile')}
        />
      )}

      {activeView === 'resume' && (
        <ResumePage
          resumeId={selectedResumeId}
          onSelectResumeId={(id) => {
            setSelectedResumeId(id);
            if (id) {
              window.history.pushState(null, '', `/resume/${id}`);
            } else {
              window.history.pushState(null, '', '/resume');
            }
          }}
          onNavigateToJobs={() => navigateTo('jobs')}
          onOpenJobDetail={handleOpenJobDetail}
        />
      )}

      {activeView === 'applications' && <ApplicationsPage />}

      {activeView === 'profile' && <ProfilePage />}

      {activeView === 'system' && <SystemPage />}
      {activeView === 'market' && <MarketPage />}

      {/* Global Modals */}
      <JobDetailModal
        jobId={selectedJobId}
        open={jobDetailOpen}
        onOpenChange={handleCloseJobDetail}
        onTailorResume={handleTailorResume}
        onApplyJob={handleApplyJob}
        onSave={() => setDataRevision((r) => r + 1)}
      />

      <JobScannerModal
        open={scannerOpen}
        onOpenChange={setScannerOpen}
        onScanCompleted={() => {
          setDataRevision((r) => r + 1);
          showToast('Quét tin tuyển dụng hoàn tất!', 'success');
        }}
      />

      <ManualIngestModal
        open={manualIngestOpen}
        onOpenChange={setManualIngestOpen}
        onIngestCompleted={() => {
          setDataRevision((r) => r + 1);
          showToast('Đã nạp tin tuyển dụng thành công!', 'success');
        }}
      />
    </AppShell>
  );
};

export const App: React.FC = () => {
  return (
    <ToastProvider>
      <AuthProvider>
        <ErrorBoundary>
          <AppContent />
        </ErrorBoundary>
      </AuthProvider>
    </ToastProvider>
  );
};

export default App;
