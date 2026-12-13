import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { Sidebar } from '../Sidebar';

const mockUseAuth = vi.fn();

vi.mock('../../../context/AuthContext', () => ({
  useAuth: () => mockUseAuth(),
}));

describe('Sidebar RBAC visibility', () => {
  it('hides Admin System & Data navigation item when isSuperuser is false', () => {
    mockUseAuth.mockReturnValue({
      currentUser: { id: 'u1', email: 'user@example.com', full_name: 'Candidate' },
      isSuperuser: false,
      isAuthenticated: true,
      logout: vi.fn(),
      openAuthModal: vi.fn(),
    });

    render(<Sidebar activeView="dashboard" onNavigate={vi.fn()} />);

    expect(screen.getByText('Dashboard')).toBeInTheDocument();
    expect(screen.queryByText('Hệ thống & Dữ liệu')).not.toBeInTheDocument();
    expect(screen.queryByText('CẤU HÌNH')).not.toBeInTheDocument();
  });

  it('shows Admin System & Data navigation item when isSuperuser is true', () => {
    mockUseAuth.mockReturnValue({
      currentUser: { id: 'a1', email: 'admin@example.com', full_name: 'Admin' },
      isSuperuser: true,
      isAuthenticated: true,
      logout: vi.fn(),
      openAuthModal: vi.fn(),
    });

    render(<Sidebar activeView="system" onNavigate={vi.fn()} />);

    expect(screen.getByText('Hệ thống & Dữ liệu')).toBeInTheDocument();
    expect(screen.getByText('CẤU HÌNH')).toBeInTheDocument();
  });

  it('marks only the active navigation item with aria-current="page"', () => {
    mockUseAuth.mockReturnValue({
      currentUser: null,
      isSuperuser: false,
      isAuthenticated: false,
      logout: vi.fn(),
      openAuthModal: vi.fn(),
    });

    render(<Sidebar activeView="jobs" onNavigate={vi.fn()} />);

    const jobsBtn = screen.getByRole('button', { name: /Khám phá việc làm/i });
    const dashBtn = screen.getByRole('button', { name: /Dashboard/i });
    expect(jobsBtn).toHaveAttribute('aria-current', 'page');
    expect(dashBtn).not.toHaveAttribute('aria-current');
  });
});
