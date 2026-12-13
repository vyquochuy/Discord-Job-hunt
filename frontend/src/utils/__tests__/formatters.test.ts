import { describe, it, expect } from 'vitest';
import {
  formatCurrency,
  getCompanyInitials,
  getSourceBadgeInfo,
} from '../formatters';

describe('getCompanyInitials', () => {
  it('returns JH for null or empty input', () => {
    expect(getCompanyInitials(null)).toBe('JH');
    expect(getCompanyInitials('')).toBe('JH');
  });

  it('strips Vietnamese company prefixes before computing initials', () => {
    expect(getCompanyInitials('Công ty TNHH FPT Software')).toBe('FS');
    expect(getCompanyInitials('Công ty Cổ phần VNG')).toBe('VN');
  });

  it('handles single-word and multi-word company names', () => {
    expect(getCompanyInitials('MoMo')).toBe('MO');
    expect(getCompanyInitials('Global Cloud Services')).toBe('GC');
  });
});

describe('getSourceBadgeInfo (source enum mapping)', () => {
  it('maps known job sources to localized display labels and badge classes', () => {
    expect(getSourceBadgeInfo('itviec').label).toBe('ITViec');
    expect(getSourceBadgeInfo('topcv').label).toBe('TopCV');
    expect(getSourceBadgeInfo('saramin').label).toBe('Saramin');
    expect(getSourceBadgeInfo('topdev').label).toBe('Saramin');
    expect(getSourceBadgeInfo('vietnamworks').label).toBe('VietnamWorks');
    expect(getSourceBadgeInfo('manual').label).toBe('Nhập tay');
    expect(getSourceBadgeInfo('mock').label).toBe('Demo');
  });

  it('falls back gracefully for unknown or null sources', () => {
    expect(getSourceBadgeInfo(null).label).toBe('Đối tác');
    expect(getSourceBadgeInfo('CustomBoard').label).toBe('CustomBoard');
  });
});

describe('formatCurrency', () => {
  it('formats VND, USD, and negotiable salaries', () => {
    expect(formatCurrency(null)).toBe('Thỏa thuận');
    expect(formatCurrency(25_000_000, 'VND')).toBe('25 triệu đ');
    expect(formatCurrency(2000, 'USD')).toBe('$2,000');
  });
});
