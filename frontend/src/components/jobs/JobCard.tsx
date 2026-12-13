import React from 'react';
import { MapPin, Laptop, Layers, DollarSign, Clock, ChevronRight } from 'lucide-react';
import { Job } from '../../types/job';
import { formatCurrency, formatDate, getCompanyInitials, getSourceBadgeInfo } from '../../utils/formatters';
import { Card } from '../ui/card';
import { Button } from '../ui/button';

export interface JobCardProps {
  job: Job;
  matchScore?: number;
  onOpenDetail: (jobId: string) => void;
  className?: string;
}

export const JobCard = React.memo(function JobCard({ job, matchScore, onOpenDetail, className }: JobCardProps) {
  const monogram = getCompanyInitials(job.company_name);
  const sourceInfo = getSourceBadgeInfo(job.source);

  const salaryText =
    job.min_salary || job.max_salary
      ? `${formatCurrency(job.min_salary, job.salary_currency)} - ${formatCurrency(job.max_salary, job.salary_currency)}`
      : 'Thỏa thuận';

  return (
    <Card
      hoverable
      onClick={() => onOpenDetail(job.id)}
      className={`p-4 sm:p-5 flex flex-col justify-between cursor-pointer ${className || ''}`}
    >
      <div>
        {/* Header: Company Avatar & Title & Source */}
        <div className="flex items-start justify-between gap-3 mb-3">
          <div className="flex items-start gap-3 min-w-0 flex-1">
            <div className="app-company-logo w-10 h-10 rounded-lg bg-surface-muted text-text-secondary font-bold text-xs flex items-center justify-center flex-shrink-0 border border-border">
              {monogram}
            </div>
            <div className="min-w-0 flex-1">
              <h3 className="text-sm sm:text-base font-semibold text-text-primary group-hover:text-primary transition-colors truncate">
                {job.title}
              </h3>
              <p className="text-xs text-text-secondary font-medium truncate mt-0.5">
                {job.company_name || 'N/A'}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-1.5 flex-shrink-0">
            <span
              className={`text-[11px] font-medium px-2 py-0.5 rounded border ${sourceInfo.colorClass}`}
              title={`Nguồn tin: ${sourceInfo.label}`}
            >
              {sourceInfo.label}
            </span>
          </div>
        </div>

        {/* Metadata badges */}
        <div className="flex items-center gap-1.5 flex-wrap text-xs text-text-secondary mb-3">
          <span className="inline-flex items-center gap-1 bg-surface-2 border border-border px-2 py-0.5 rounded text-[11px]">
            <MapPin className="w-3 h-3 text-text-muted" />
            <span className="truncate max-w-[120px]">{job.location || 'Việt Nam'}</span>
          </span>

          <span className="inline-flex items-center gap-1 bg-primary-50 border border-primary-200 text-primary-700 px-2 py-0.5 rounded text-[11px]">
            <Laptop className="w-3 h-3 text-primary-500" />
            <span>{job.work_mode === 'REMOTE' ? 'Từ xa' : job.work_mode === 'HYBRID' ? 'Linh hoạt' : job.work_mode === 'ONSITE' ? 'Tại văn phòng' : (job.work_mode || 'Tại văn phòng')}</span>
          </span>

          {job.level && job.level.toUpperCase() !== 'UNKNOWN' && (
            <span className="inline-flex items-center gap-1 bg-surface-2 border border-border px-2 py-0.5 rounded text-[11px]">
              <Layers className="w-3 h-3 text-text-muted" />
              <span>{job.level}</span>
            </span>
          )}

          {(job.min_salary || job.max_salary) && (
            <span className="inline-flex items-center gap-1 bg-success-50 border border-success-200 text-success-700 px-2 py-0.5 rounded text-[11px] font-medium">
              <DollarSign className="w-3 h-3 text-success-600" />
              <span>{salaryText}</span>
            </span>
          )}

          {matchScore !== undefined && (
            <span
              className={`inline-flex items-center gap-1 px-2 py-0.5 rounded text-[11px] font-bold border ${
                matchScore >= 80
                  ? 'bg-success-50 text-success-700 border-success-200'
                  : matchScore >= 60
                  ? 'bg-warning-50 text-warning-700 border-warning-200'
                  : 'bg-surface-2 text-text-secondary border-border'
              }`}
            >
              {Math.round(matchScore)}% Match
            </span>
          )}
        </div>

        {/* Snippet */}
        {(() => {
          const rawSnippet = job.description_snippet || job.description || job.description_raw || '';
          const cleanSnippet = rawSnippet.replace(/<[^>]*>?/gm, '').trim();
          if (!cleanSnippet) {
            const skills = ((job as any).skills || []).slice(0, 5).map((s: any) => s.canonical_name || s.skill_name || s.name || s).join(', ');
            if (skills) return <p className="text-xs text-text-secondary line-clamp-2 leading-relaxed mb-4">{skills}</p>;
            return <p className="text-xs text-text-secondary line-clamp-2 leading-relaxed mb-4">{salaryText} · {sourceInfo.label}</p>;
          }
          return (
            <p className="text-xs text-text-secondary line-clamp-2 leading-relaxed mb-4">
              {cleanSnippet}
            </p>
          );
        })()}
      </div>

      {/* Footer */}
      <div className="flex items-center justify-between pt-3 border-t border-border mt-auto text-xs text-text-muted">
        <div className="flex items-center gap-1">
          <Clock className="w-3.5 h-3.5 text-text-muted" />
          <span>{formatDate(job.posted_at || job.created_at)}</span>
        </div>

        <Button
          variant="outline"
          size="xs"
          onClick={(e) => {
            e.stopPropagation();
            onOpenDetail(job.id);
          }}
          className="text-xs gap-1"
        >
          <span>Chi tiết</span>
          <ChevronRight className="w-3.5 h-3.5 text-text-muted" />
        </Button>
      </div>
    </Card>
  );
});
JobCard.displayName = 'JobCard';
