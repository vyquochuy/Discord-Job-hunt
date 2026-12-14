import React, { useEffect, useMemo, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import { extractErrorMessage } from '../api/client';
import * as jobsApi from '../api/jobs.api';
import * as matchesApi from '../api/matches.api';
import { Job, JobFilterParams, JobFiltersResponse } from '../types/job';
import { PageHeader } from '../components/layout/PageHeader';
import { JobCard } from '../components/jobs/JobCard';
import { JobCardSkeleton } from '../components/ui/skeleton';
import { EmptyState } from '../components/ui/empty-state';
import { Button } from '../components/ui/button';
import { Input } from '../components/ui/input';
import { Select } from '../components/ui/select';
import { Sheet, SheetContent } from '../components/ui/sheet';
import {
  Search,
  Filter,
  Plus,
  RotateCcw,
  SlidersHorizontal,
  Briefcase,
  Bookmark,
} from 'lucide-react';

export interface JobsPageProps {
  refreshKey?: number;
  onOpenJobDetail: (jobId: string) => void;
  onOpenManualIngest: () => void;
  onOpenScanner: () => void;
}

const PAGE_SIZE = 12;

type Tab = 'all' | 'saved';
type Sort = 'newest' | 'salary_desc' | 'match_score';

const SORT_OPTIONS: { value: Sort; label: string }[] = [
  { value: 'newest', label: 'Mới nhất' },
  { value: 'salary_desc', label: 'Lương cao nhất' },
  { value: 'match_score', label: 'Độ phù hợp cao nhất' },
];

function readSearchParams() {
  const s = new URLSearchParams(window.location.search);
  const page = Math.max(1, parseInt(s.get('page') || '1', 10) || 1);
  return {
    tab: (s.get('tab') as Tab) || 'all',
    sort: (s.get('sort') as Sort) || 'newest',
    keyword: s.get('q') || '',
    work_mode: s.get('work_mode') || '',
    level: s.get('level') || '',
    source: s.get('source') || '',
    location: s.get('location') || '',
    page,
  };
}

function writeSearchParams(next: URLSearchParams) {
  const pathname = window.location.pathname;
  const qs = next.toString();
  window.history.replaceState(null, '', qs ? `${pathname}?${qs}` : pathname);
}

export const JobsPage: React.FC<JobsPageProps> = ({
  refreshKey = 0,
  onOpenJobDetail,
  onOpenManualIngest,
  onOpenScanner,
}) => {
  const { isAuthenticated } = useAuth();
  const { showToast } = useToast();

  const [jobs, setJobs] = useState<Job[]>([]);
  const [loading, setLoading] = useState(true);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [catalog, setCatalog] = useState<JobFiltersResponse>({ sources: [], levels: [], work_modes: [], locations: [] });
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const filterOptions = (key: keyof JobFiltersResponse, label: string) => [
    { value: '', label },
    ...catalog[key].map(option => ({ value: option.value, label: `${option.label} (${option.count})` })),
  ];
  const workModeOptions = filterOptions('work_modes', 'Tất cả hình thức');
  const levelOptions = filterOptions('levels', 'Tất cả cấp bậc');
  const sourceOptions = filterOptions('sources', 'Tất cả nguồn tin');
  const locationOptions = filterOptions('locations', 'Tất cả địa điểm');

  useEffect(() => {
    let active = true;
    jobsApi.getJobFilters().then(data => {
      if (active) setCatalog(data);
    }).catch((err: unknown) => {
      if (active) showToast(`Không thể tải bộ lọc: ${extractErrorMessage(err)}`, 'error');
    });
    return () => { active = false; };
  }, [showToast]);

  // Filters state (initialized lazily from URL so F5 keeps filters without mount overwrite)
  const [initialParams] = useState(() => readSearchParams());
  const [tab, setTab] = useState<Tab>(initialParams.tab);
  const [sort, setSort] = useState<Sort>(initialParams.sort);
  const [keyword, setKeyword] = useState(initialParams.keyword);
  const [debouncedKeyword, setDebouncedKeyword] = useState(initialParams.keyword);
  const [workMode, setWorkMode] = useState(initialParams.work_mode);
  const [level, setLevel] = useState(initialParams.level);
  const [source, setSource] = useState(initialParams.source);
  const [location, setLocation] = useState(initialParams.location);

  // Match scores for "Độ phù hợp cao nhất" (GET /jobs has no per-user score).
  const [matchScores, setMatchScores] = useState<Record<string, number>>({});

  useEffect(() => {
    if (sort !== 'match_score' || !isAuthenticated) {
      return;
    }
    let active = true;
    (async () => {
      const scores: Record<string, number> = {};
      try {
        for (let p = 1; p <= 3; p++) {
          const res = await matchesApi.listMatches(p, 100);
          const items = res?.items ?? [];
          for (const item of items) scores[item.job_id] = item.score;
          if (items.length < 100 || p * 100 >= (res?.total ?? 0)) break;
        }
        if (active) setMatchScores(scores);
      } catch (err: unknown) {
        if (active) {
          setMatchScores({});
          showToast(`Không thể tải điểm phù hợp: ${extractErrorMessage(err)}`, 'error');
        }
      }
    })();
    return () => {
      active = false;
    };
  }, [sort, isAuthenticated, showToast]);

  useEffect(() => {
    setPage(initialParams.page);
  }, [initialParams.page]);

  // Debounce search input (350ms) — only reset page when keyword actually changes
  useEffect(() => {
    if (keyword === debouncedKeyword) return;
    const handler = setTimeout(() => {
      setDebouncedKeyword(keyword);
      setPage(1);
    }, 350);
    return () => clearTimeout(handler);
  }, [keyword, debouncedKeyword]);

  // Push every filter/tab/sort/page change to URL (replaceState, no history noise)
  useEffect(() => {
    const next = new URLSearchParams();
    if (tab !== 'all') next.set('tab', tab);
    if (sort !== 'newest') next.set('sort', sort);
    if (keyword) next.set('q', keyword);
    if (workMode) next.set('work_mode', workMode);
    if (level) next.set('level', level);
    if (source) next.set('source', source);
    if (location) next.set('location', location);
    next.set('page', String(page));
    writeSearchParams(next);
  }, [tab, sort, keyword, workMode, level, source, location, page]);

  // Restore filters on browser back/forward (popstate)
  useEffect(() => {
    const onPopState = () => {
      const p = readSearchParams();
      setTab(p.tab);
      setSort(p.sort);
      setKeyword(p.keyword);
      setDebouncedKeyword(p.keyword);
      setWorkMode(p.work_mode);
      setLevel(p.level);
      setSource(p.source);
      setLocation(p.location);
      setPage(p.page);
    };
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, []);

  const activeFiltersCount = [workMode, level, source, location].filter(Boolean).length;

  // Mobile filters drawer
  const [mobileFilterOpen, setMobileFilterOpen] = useState(false);

  useEffect(() => {
    let active = true;
    setLoading(true);
    const load = async () => {
      if (tab === 'saved') {
        if (!isAuthenticated) {
          if (active) { setJobs([]); setTotal(0); setLoading(false); }
          return;
        }
        try {
          const saved = await jobsApi.getSavedJobs();
          if (!active) return;
          setJobs(saved.map(s => s.job).filter(Boolean));
          setTotal(saved.length);
        } catch (err: unknown) {
          if (active) {
            setJobs([]);
            setTotal(0);
            showToast(`Không thể tải danh sách đã lưu: ${extractErrorMessage(err)}`, 'error');
          }
        } finally {
          if (active) setLoading(false);
        }
        return;
      }
      const params: JobFilterParams = {
        keyword: debouncedKeyword.trim() || undefined,
        work_mode: workMode || undefined,
        level: level || undefined,
        source: source || undefined,
        location: location || undefined,
        page,
        page_size: PAGE_SIZE,
      };
      jobsApi.getJobs(params).then(res => {
        if (!active) return;
        setJobs(res.items);
        setTotal(res.total);
        const lastPage = Math.max(1, Math.ceil(res.total / PAGE_SIZE));
        if (page > lastPage) setPage(lastPage);
      }).catch((err: unknown) => {
        if (active) {
          setJobs([]);
          setTotal(0);
          showToast(`Không thể tải danh sách việc làm: ${extractErrorMessage(err)}`, 'error');
        }
      }).finally(() => {
        if (active) setLoading(false);
      });
    };
    load();
    return () => { active = false; };
  }, [debouncedKeyword, workMode, level, source, location, page, tab, refreshKey, isAuthenticated, showToast]);

  const displayJobs = useMemo(() => {
    const list = [...jobs];
    if (sort === 'salary_desc') {
      list.sort((a, b) => {
        const sa = Math.max(a.max_salary ?? a.min_salary ?? -1, -1);
        const sb = Math.max(b.max_salary ?? b.min_salary ?? -1, -1);
        return sb - sa;
      });
    } else if (sort === 'match_score') {
      // Sắp xếp theo điểm phù hợp của người dùng hiện tại; tin chưa có điểm xuống cuối.
      list.sort((a, b) => {
        const sa = matchScores[a.id] ?? -1;
        const sb = matchScores[b.id] ?? -1;
        if (sb !== sa) return sb - sa;
        const da = new Date(a.posted_at || a.created_at || 0).getTime();
        const db = new Date(b.posted_at || b.created_at || 0).getTime();
        return db - da;
      });
    } else {
      list.sort((a, b) => {
        const da = new Date(a.posted_at || a.created_at || 0).getTime();
        const db = new Date(b.posted_at || b.created_at || 0).getTime();
        return db - da;
      });
    }
    return list;
  }, [jobs, sort, matchScores]);

  const handleResetFilters = () => {
    setKeyword('');
    setDebouncedKeyword('');
    setWorkMode('');
    setLevel('');
    setSource('');
    setLocation('');
    setPage(1);
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <PageHeader
        title="Khám phá & Tìm kiếm việc làm"
        description={`Tổng cộng ${total.toLocaleString('vi-VN')} tin tuyển dụng IT đang được theo dõi và chuẩn hóa.`}
        actions={
          <>
            <Button
              variant="outline"
              size="sm"
              onClick={onOpenManualIngest}
              icon={<Plus className="w-3.5 h-3.5" />}
            >
              <span>Thêm JD</span>
            </Button>
            <Button
              variant="primary"
              size="sm"
              onClick={onOpenScanner}
              icon={<Search className="w-3.5 h-3.5" />}
            >
              <span>Quét tin mới</span>
            </Button>
          </>
        }
      />

      {/* Filter Bar */}
      <div className="p-3.5 bg-surface border border-border rounded-lg shadow-card space-y-3">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div className="flex items-center gap-2.5 w-full sm:w-auto">
            {/* Main search input */}
            <div className="flex-1 min-w-0">
              <Input
                type="text"
                placeholder="Tìm theo chức danh, công ty hoặc kỹ năng (Golang, Python, React, AWS)..."
                value={keyword}
                onChange={(e) => setKeyword(e.target.value)}
                icon={<Search className="w-4 h-4 text-text-muted" />}
              />
            </div>

            {/* Sort dropdown */}
            <Select
              aria-label="Sắp xếp theo"
              value={sort}
              onChange={(e) => { setSort(e.target.value as Sort); setPage(1); }}
              options={SORT_OPTIONS.map(o => ({ value: o.value, label: o.label }))}
              className="max-w-[170px] shrink-0"
            />
            {sort === 'match_score' && !isAuthenticated && (
              <p className="text-[11px] text-text-muted shrink-0">
                Đăng nhập để sắp xếp theo điểm phù hợp; hiện sắp xếp theo ngày đăng.
              </p>
            )}

            {/* Tab toggle: Tất cả / Đã lưu */}
            <div className="inline-flex items-center border border-border rounded-md bg-surface overflow-hidden shrink-0">
              <Button
                variant={tab === 'all' ? 'primary' : 'outline'}
                size="sm"
                onClick={() => { setTab('all'); setPage(1); }}
                className="px-3 text-xs"
              >
                <span>Tất cả</span>
              </Button>
              <Button
                variant={tab === 'saved' ? 'primary' : 'outline'}
                size="sm"
                disabled={!isAuthenticated}
                onClick={() => { setTab('saved'); setPage(1); }}
                className="px-3 text-xs"
              >
                <Bookmark className="w-3.5 h-3.5 mr-1.5" />
                <span>Đã lưu</span>
              </Button>
            </div>

            {/* Mobile Filter Sheet Trigger */}
            <div className="sm:hidden flex-shrink-0">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setMobileFilterOpen(true)}
                className="gap-1.5"
              >
                <SlidersHorizontal className="w-3.5 h-3.5" />
                <span>Lọc</span>
                {activeFiltersCount > 0 && (
                  <span className="w-4 h-4 rounded-full bg-primary text-white text-[10px] font-bold flex items-center justify-center">
                    {activeFiltersCount}
                  </span>
                )}
              </Button>
            </div>
          </div>

          <div className="w-full sm:w-auto flex justify-end">
            {(activeFiltersCount > 0 || keyword) && (
              <Button
                variant="ghost"
                size="sm"
                onClick={handleResetFilters}
                className="w-auto text-xs text-text-muted hover:text-text-primary gap-1"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                <span>Đặt lại</span>
              </Button>
            )}
          </div>
        </div>

        {/* Desktop Filter Row (Hidden on mobile) */}
        <div className="hidden sm:grid sm:grid-cols-2 md:grid-cols-4 lg:grid-cols-5 gap-2.5 pt-1">
          <Select
            aria-label="Hình thức làm việc"
            value={workMode}
            onChange={(e) => { setWorkMode(e.target.value); setPage(1); }}
            options={workModeOptions}
          />
          <Select
            aria-label="Cấp bậc"
            value={level}
            onChange={(e) => { setLevel(e.target.value); setPage(1); }}
            options={levelOptions}
          />
          <Select
            aria-label="Nguồn tin"
            value={source}
            onChange={(e) => { setSource(e.target.value); setPage(1); }}
            options={sourceOptions}
          />
          <Select
            aria-label="Địa điểm làm việc"
            value={location}
            onChange={(e) => { setLocation(e.target.value); setPage(1); }}
            options={locationOptions}
          />

          <div className="flex items-center gap-2">
            {(activeFiltersCount > 0 || keyword) && (
              <Button
                variant="ghost"
                size="sm"
                onClick={handleResetFilters}
                className="w-full text-xs text-text-muted hover:text-text-primary gap-1"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                <span>Đặt lại</span>
              </Button>
            )}
          </div>
        </div>
      </div>

      {/* Mobile Filters Sheet */}
      <Sheet open={mobileFilterOpen} onOpenChange={setMobileFilterOpen}>
        <SheetContent side="right" className="p-5 space-y-4">
          <div className="flex items-center justify-between pb-3 border-b border-border">
            <div className="flex items-center gap-2 font-semibold text-text-primary">
              <Filter className="w-4 h-4 text-primary" />
              <span>Bộ lọc nâng cao</span>
            </div>
            {activeFiltersCount > 0 && (
              <button
                onClick={handleResetFilters}
                className="text-xs text-primary font-medium hover:underline"
              >
                Đặt lại
              </button>
            )}
          </div>

          <div className="space-y-3.5">
            <Select
              label="Hình thức làm việc"
              value={workMode}
              onChange={(e) => { setWorkMode(e.target.value); setPage(1); }}
              options={workModeOptions}
            />
            <Select
              label="Cấp bậc"
              value={level}
              onChange={(e) => { setLevel(e.target.value); setPage(1); }}
              options={levelOptions}
            />
            <Select
              label="Nguồn cào dữ liệu"
              value={source}
              onChange={(e) => { setSource(e.target.value); setPage(1); }}
              options={sourceOptions}
            />
            <Select
              label="Địa điểm làm việc"
              value={location}
              onChange={(e) => { setLocation(e.target.value); setPage(1); }}
              options={locationOptions}
            />
          </div>

          <div className="pt-4 mt-auto border-t border-border">
            <Button
              variant="primary"
              size="md"
              className="w-full justify-center"
              onClick={() => setMobileFilterOpen(false)}
            >
              Áp dụng bộ lọc
            </Button>
          </div>
        </SheetContent>
      </Sheet>

      {/* Jobs Grid */}
      {loading ? (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {Array(6)
            .fill(0)
            .map((_, i) => (
              <JobCardSkeleton key={i} />
            ))}
        </div>
      ) : displayJobs.length === 0 ? (
        <EmptyState
          icon={<Briefcase className="w-6 h-6 text-text-muted" />}
          title={tab === 'saved' ? 'Chưa có tin tuyển dụng nào được lưu' : 'Không tìm thấy tin tuyển dụng phù hợp'}
          description={tab === 'saved'
            ? 'Lưu các tin quan tâm từ chi tiết công việc, sau đó quay lại đây để xem lại.'
            : 'Hãy thử thay đổi từ khóa, xóa bớt điều kiện lọc hoặc quét thêm tin mới từ các sàn đối tác.'}
          action={
            <div className="flex gap-2">
              <Button variant="outline" size="sm" onClick={handleResetFilters}>
                <RotateCcw className="w-3.5 h-3.5" />
                <span>Đặt lại bộ lọc</span>
              </Button>
              <Button variant="primary" size="sm" onClick={onOpenScanner}>
                <Search className="w-3.5 h-3.5" />
                <span>Quét thêm tin</span>
              </Button>
            </div>
          }
        />
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {displayJobs.map((job) => (
            <JobCard key={job.id} job={job} onOpenDetail={onOpenJobDetail} />
          ))}
        </div>
      )}
      {tab === 'all' && (
        <nav aria-label="Phân trang việc làm" className="flex flex-wrap items-center justify-between gap-3">
          <p role="status" className="text-sm text-text-muted">
            {total === 0 ? 0 : (page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, total)} / {total.toLocaleString('vi-VN')} tin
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
      )}
    </div>
  );
};
