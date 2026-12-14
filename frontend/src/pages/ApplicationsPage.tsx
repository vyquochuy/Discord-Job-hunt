import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import * as applicationsApi from '../api/applications.api';
import { Application, ApplicationStatus } from '../types/application';
import { PageHeader } from '../components/layout/PageHeader';
import { Card } from '../components/ui/card';
import { Button } from '../components/ui/button';
import { Badge } from '../components/ui/badge';
import { EmptyState } from '../components/ui/empty-state';
import { Input } from '../components/ui/input';
import { Select } from '../components/ui/select';
import { formatDate } from '../utils/formatters';
import { Send, LogIn, Clock, Mail, Loader2, Search, Filter, X } from 'lucide-react';

const PAGE_SIZE = 10;

const STATUS_OPTIONS: ApplicationStatus[] = [
  'DRAFT',
  'READY',
  'SENT',
  'INTERVIEW',
  'OFFER',
  'REJECTED',
  'FAILED',
];

const STATUS_FILTERS: { value: 'ALL' | ApplicationStatus; label: string }[] = [
  { value: 'ALL', label: 'Tất cả trạng thái' },
  { value: 'DRAFT', label: 'Bản nháp (DRAFT)' },
  { value: 'SENT', label: 'Đã gửi (SENT)' },
  { value: 'INTERVIEW', label: 'Phỏng vấn (INTERVIEW)' },
  { value: 'OFFER', label: 'Offer (OFFER)' },
];

export const ApplicationsPage: React.FC = () => {
  const { isAuthenticated, openAuthModal } = useAuth();
  const { showToast } = useToast();

  const [applications, setApplications] = useState<Application[]>([]);
  const [loading, setLoading] = useState(true);
  const [updatingId, setUpdatingId] = useState<string | null>(null);
  const [savingNoteId, setSavingNoteId] = useState<string | null>(null);

  // UX filters (client-side; backend trả về danh sách thô, FE đối soát & phân trang)
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState<'ALL' | ApplicationStatus>('ALL');
  const [page, setPage] = useState(1);
  const [notes, setNotes] = useState<Record<string, string>>({});

  const fetchApplications = useCallback(async () => {
    if (!isAuthenticated) {
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const list = await applicationsApi.getApplications(1, 100);
      setApplications(list || []);
    } catch (err: unknown) {
      const e = err as Error;
      showToast(`Không thể tải đơn ứng tuyển: ${e.message}`, 'error');
    } finally {
      setLoading(false);
    }
  }, [isAuthenticated, showToast]);

  useEffect(() => {
    fetchApplications();
  }, [fetchApplications]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return applications.filter((app) => {
      const matchSearch =
        !q ||
        app.subject?.toLowerCase().includes(q) ||
        app.recipient_email?.toLowerCase().includes(q) ||
        app.channel?.toLowerCase().includes(q);
      const matchStatus = statusFilter === 'ALL' || app.status === statusFilter;
      return matchSearch && matchStatus;
    });
  }, [applications, search, statusFilter]);

  const totalPages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  // Clamp for rendering instead of calling setPage during render (React warnings).
  const safePage = Math.min(page, totalPages);
  const paginated = useMemo(
    () => filtered.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE),
    [filtered, safePage]
  );

  useEffect(() => {
    if (page > totalPages) setPage(totalPages);
  }, [page, totalPages]);

  const handleStatusChange = async (appId: string, newStatus: ApplicationStatus) => {
    setUpdatingId(appId);
    try {
      await applicationsApi.updateApplicationStatus(appId, newStatus);
      setApplications((prev) =>
        prev.map((app) => (app.id === appId ? { ...app, status: newStatus } : app))
      );
      showToast(`Đã cập nhật trạng thái sang ${newStatus}!`, 'success');
    } catch (err: unknown) {
      const e = err as Error;
      showToast(`Không thể cập nhật trạng thái: ${e.message}`, 'error');
    } finally {
      setUpdatingId(null);
    }
  };

  const handleNotesChange = (appId: string, value: string) => {
    setNotes((prev) => ({ ...prev, [appId]: value }));
    setApplications((prev) =>
      prev.map((app) => (app.id === appId ? { ...app, notes: value } : app))
    );
  };

  const handleSaveNotes = async (appId: string) => {
    const current =
      notes[appId] ?? applications.find((app) => app.id === appId)?.notes ?? '';
    setSavingNoteId(appId);
    try {
      const updated = await applicationsApi.updateApplicationNotes(appId, current);
      setApplications((prev) =>
        prev.map((app) => (app.id === appId ? { ...app, notes: updated.notes ?? null } : app))
      );
      setNotes((prev) => {
        const next = { ...prev };
        delete next[appId];
        return next;
      });
      showToast('Đã lưu ghi chú phỏng vấn!', 'success');
    } catch (err: unknown) {
      const e = err as Error;
      showToast(`Không thể lưu ghi chú: ${e.message}`, 'error');
    } finally {
      setSavingNoteId(null);
    }
  };

  const getStatusBadge = (status: ApplicationStatus) => {
    switch (status) {
      case 'SENT':
        return <Badge variant="success">Đã gửi (SENT)</Badge>;
      case 'INTERVIEW':
        return <Badge variant="warning">Phỏng vấn (INTERVIEW)</Badge>;
      case 'OFFER':
        return <Badge variant="purple">Offer (OFFER)</Badge>;
      case 'REJECTED':
        return <Badge variant="danger">Từ chối (REJECTED)</Badge>;
      case 'FAILED':
        return <Badge variant="danger">Thất bại (FAILED)</Badge>;
      case 'READY':
        return <Badge variant="primary">Sẵn sàng (READY)</Badge>;
      case 'DRAFT':
      default:
        return <Badge variant="slate">Bản nháp (DRAFT)</Badge>;
    }
  };

  if (!isAuthenticated) {
    return (
      <div className="space-y-6">
        <PageHeader
          title="Quản lý đơn nộp"
          description="Theo dõi hành trình ứng tuyển và trạng thái phản hồi từ nhà tuyển dụng."
        />
        <EmptyState
          icon={<Send className="w-6 h-6 text-primary" />}
          title="Yêu cầu Đăng nhập"
          description="Đăng nhập để theo dõi trạng thái, nhật ký gửi thư và quản lý danh sách các công việc bạn đã nộp đơn."
          action={
            <Button variant="primary" size="sm" onClick={() => openAuthModal('login', 'applications')}>
              <LogIn className="w-3.5 h-3.5" />
              <span>Đăng nhập ngay</span>
            </Button>
          }
        />
      </div>
    );
  }

  const activeFiltersCount = (statusFilter !== 'ALL' ? 1 : 0) + (search ? 1 : 0);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Quản lý đơn nộp"
        description={`Tổng số ${applications.length} vị trí đã được nộp hoặc lên lịch theo dõi. ${filtered.length !== applications.length ? `${filtered.length} khớp với bộ lọc.` : ''}`}
      />

      {/* Search & Filter bar */}
      <div className="p-3.5 bg-surface border border-border rounded-lg shadow-card space-y-3">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div className="flex items-center gap-2.5 w-full sm:w-auto">
            <div className="flex-1 min-w-0">
              <Input
                type="text"
                placeholder="Tìm theo vị trí, kênh hoặc email người nhận..."
                value={search}
                onChange={(e) => { setSearch(e.target.value); setPage(1); }}
                icon={<Search className="w-4 h-4 text-text-muted" />}
              />
            </div>
            <Select
              aria-label="Trạng thái đơn"
              value={statusFilter}
              onChange={(e) => { setStatusFilter(e.target.value as 'ALL' | ApplicationStatus); setPage(1); }}
              options={STATUS_FILTERS.map(o => ({ value: o.value, label: o.label }))}
              className="max-w-[220px] shrink-0"
            />
            {(activeFiltersCount > 0) && (
              <Button variant="ghost" size="sm" onClick={() => { setSearch(''); setStatusFilter('ALL'); setPage(1); }} className="text-xs gap-1">
                <X className="w-3.5 h-3.5" />
                <span>Đặt lại</span>
              </Button>
            )}
          </div>
          <div className="sm:hidden flex items-center gap-2">
            <Filter className="w-3.5 h-3.5 text-text-muted" />
            <span className="text-xs text-text-muted">
              {activeFiltersCount > 0 ? `${activeFiltersCount} bộ lọc đang áp` : 'Không có bộ lọc'}
            </span>
          </div>
        </div>
      </div>

      {loading ? (
        <div className="py-16 flex flex-col items-center justify-center gap-3 text-text-muted">
          <Loader2 className="w-7 h-7 text-primary animate-spin" />
          <p className="text-sm font-medium">Đang tải danh sách đơn ứng tuyển...</p>
        </div>
      ) : filtered.length === 0 ? (
        <EmptyState
          icon={<Send className="w-6 h-6 text-text-muted" />}
          title="Chưa có đơn ứng tuyển nào khớp"
          description="Hãy thử thay đổi từ khóa tìm kiếm hoặc bỏ lọc trạng thái."
          action={
            <div className="flex gap-2">
              <Button variant="outline" size="sm" onClick={() => { setSearch(''); setStatusFilter('ALL'); setPage(1); }}>
                <X className="w-3.5 h-3.5" />
                <span>Đặt lại bộ lọc</span>
              </Button>
            </div>
          }
        />
      ) : (
        <>
          {/* Desktop Table View (>= 768px) */}
          <div className="hidden md:block bg-surface border border-border rounded-lg shadow-card overflow-hidden">
            <table className="w-full text-left text-xs sm:text-sm">
              <thead className="bg-surface-2 border-b border-border text-text-secondary uppercase text-[11px] font-semibold">
                <tr>
                  <th className="p-4">Vị trí / Tiêu đề</th>
                  <th className="p-4">Kênh nộp</th>
                  <th className="p-4">Người nhận</th>
                  <th className="p-4">Trạng thái hiện tại</th>
                  <th className="p-4">Ghi chú phỏng vấn</th>
                  <th className="p-4 text-right">Chuyển trạng thái</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {paginated.map((app) => (
                  <tr key={app.id} className="hover:bg-surface-2 transition-colors">
                    <td className="p-4 font-semibold text-text-primary">
                      {app.subject || 'Đơn ứng tuyển công việc'}
                    </td>
                    <td className="p-4 text-text-secondary whitespace-nowrap">
                      <span className="font-mono text-xs">{app.channel || 'EMAIL'}</span>
                    </td>
                    <td className="p-4 text-text-secondary max-w-xs truncate">
                      {app.recipient_email || '—'}
                    </td>
                    <td className="p-4 whitespace-nowrap">{getStatusBadge(app.status)}</td>
                    <td className="p-4">
                      <Input
                        value={notes[app.id] ?? app.notes ?? ''}
                        onChange={(e) => handleNotesChange(app.id, e.target.value)}
                        placeholder="Ghi chú phỏng vấn..."
                        className="h-8 px-2 text-[11px]"
                      />
                      <button
                        type="button"
                        disabled={savingNoteId === app.id}
                        onClick={() => handleSaveNotes(app.id)}
                        className="mt-1 text-[10px] text-primary font-medium hover:underline disabled:opacity-50 disabled:no-underline"
                      >
                        {savingNoteId === app.id ? 'Đang lưu...' : 'Lưu ghi chú'}
                      </button>
                    </td>
                    <td className="p-4 text-right whitespace-nowrap">
                      <select
                        value={app.status}
                        disabled={updatingId === app.id}
                        onChange={(e) => handleStatusChange(app.id, e.target.value as ApplicationStatus)}
                        className="bg-surface border border-border rounded px-2.5 py-1 text-xs text-text-primary focus:outline-none focus:ring-1 focus:ring-primary cursor-pointer disabled:opacity-50"
                      >
                        {STATUS_OPTIONS.map((st) => (
                          <option key={st} value={st}>
                            {st}
                          </option>
                        ))}
                      </select>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {/* Mobile Card View (< 768px) */}
          <div className="md:hidden space-y-3">
            {paginated.map((app) => (
              <Card key={app.id} className="p-4 space-y-3">
                <div className="flex items-start justify-between gap-2">
                  <h4 className="text-sm font-semibold text-text-primary">
                    {app.subject || 'Đơn ứng tuyển công việc'}
                  </h4>
                  {getStatusBadge(app.status)}
                </div>

                <div className="space-y-1.5 text-xs text-text-secondary">
                  {app.recipient_email && (
                    <div className="flex items-center gap-1.5 text-text-muted">
                      <Mail className="w-3.5 h-3.5 text-text-muted" />
                      <span className="truncate">{app.recipient_email}</span>
                    </div>
                  )}
                  <div className="flex items-center gap-1.5 text-text-muted">
                    <Clock className="w-3.5 h-3.5 text-text-muted" />
                    <span>Nộp lúc: {formatDate(app.sent_at || app.created_at)}</span>
                  </div>
                </div>

                <div className="space-y-2">
                  <Input
                    value={notes[app.id] ?? app.notes ?? ''}
                    onChange={(e) => handleNotesChange(app.id, e.target.value)}
                    placeholder="Ghi chú phỏng vấn..."
                    className="h-8 px-3 text-xs"
                  />
                  <button
                    type="button"
                    disabled={savingNoteId === app.id}
                    onClick={() => handleSaveNotes(app.id)}
                    className="text-[10px] text-primary font-medium hover:underline disabled:opacity-50 disabled:no-underline"
                  >
                    {savingNoteId === app.id ? 'Đang lưu...' : 'Lưu ghi chú'}
                  </button>
                </div>

                <div className="pt-2.5 border-t border-border flex items-center justify-between gap-3">
                  <span className="text-xs font-medium text-text-secondary">Cập nhật:</span>
                  <select
                    value={app.status}
                    disabled={updatingId === app.id}
                    onChange={(e) => handleStatusChange(app.id, e.target.value as ApplicationStatus)}
                    className="bg-surface border border-border rounded px-3 py-1.5 text-xs text-text-primary focus:outline-none focus:ring-1 focus:ring-primary cursor-pointer disabled:opacity-50 flex-1 max-w-[160px]"
                  >
                    {STATUS_OPTIONS.map((st) => (
                      <option key={st} value={st}>
                        {st}
                      </option>
                    ))}
                  </select>
                </div>
              </Card>
            ))}
          </div>

          {/* Pagination */}
          <nav aria-label="Phân trang đơn ứng tuyển" className="flex flex-wrap items-center justify-between gap-3">
            <p role="status" className="text-sm text-text-muted">
              {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, filtered.length)} / {filtered.length.toLocaleString('vi-VN')} đơn
            </p>
            <div className="flex items-center gap-1">
              <Button variant="outline" size="sm" disabled={loading || page <= 1} onClick={() => setPage(page - 1)} aria-label="Trang trước">Trước</Button>
              {Array.from({ length: Math.min(5, totalPages) }, (_, index) =>
                Math.max(1, Math.min(page - 2, totalPages - 4)) + index
              ).map(number => (
                <Button key={number} variant={number === page ? 'primary' : 'outline'} size="sm"
                  aria-label={`Trang ${number}`} aria-current={number === page ? 'page' : undefined}
                  disabled={loading} onClick={() => setPage(number)}>{number}</Button>
              ))}
              <Button variant="outline" size="sm" disabled={loading || page >= totalPages} onClick={() => setPage(page + 1)} aria-label="Trang sau">Sau</Button>
            </div>
          </nav>
        </>
      )}
    </div>
  );
};
