import React, { useEffect, useState, useCallback, useRef } from 'react';
import { useAuth } from '../context/AuthContext';
import { useToast } from '../context/ToastContext';
import * as profileApi from '../api/profile.api';
import { CandidateProfile } from '../types/candidate';
import { PageHeader } from '../components/layout/PageHeader';
import { Card, CardHeader, CardTitle, CardDescription, CardContent, CardFooter } from '../components/ui/card';
import { Button } from '../components/ui/button';
import { Input } from '../components/ui/input';
import { EmptyState } from '../components/ui/empty-state';
import {
  User,
  UploadCloud,
  Save,
  RefreshCw,
  LogIn,
  Loader2,
  X,
} from 'lucide-react';

export const ProfilePage: React.FC = () => {
  const { isAuthenticated, isSuperuser, openAuthModal, refreshCurrentUser } = useAuth();
  const { showToast } = useToast();

  const fileInputRef = useRef<HTMLInputElement>(null);

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const [profileData, setProfileData] = useState<CandidateProfile | null>(null);

  // Form fields
  const [fullName, setFullName] = useState('');
  const [headline, setHeadline] = useState('');
  const [email, setEmail] = useState('');
  const [phone, setPhone] = useState('');
  const [location, setLocation] = useState('');
  const [targetRoles, setTargetRoles] = useState('');
  const [targetLocations, setTargetLocations] = useState('');
  const [summary, setSummary] = useState('');

  // Synced skills / projects / experiences (editable inline, single source of truth)
  const [skills, setSkills] = useState<string[]>([]);
  const [projects, setProjects] = useState<NonNullable<CandidateProfile['projects']>>([]);
  const [experiences, setExperiences] = useState<NonNullable<CandidateProfile['experiences']>>([]);
  const [newSkill, setNewSkill] = useState('');
  const [editingProjIdx, setEditingProjIdx] = useState<number | null>(null);
  const [projDraft, setProjDraft] = useState<{ name: string; role?: string; description?: string } | null>(null);
  const [editingExpIdx, setEditingExpIdx] = useState<number | null>(null);
  const [expDraft, setExpDraft] = useState<{ company: string; role: string; start_date?: string; end_date?: string; description?: string } | null>(null);

  const fetchProfile = useCallback(async () => {
    if (!isAuthenticated) {
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const data = await profileApi.getProfile();
      setProfileData(data);
      setFullName(data.full_name || '');
      setHeadline(data.headline || '');
      setEmail(data.email || '');
      setPhone(data.phone || '');
      setLocation(data.location || '');
      setSummary(data.summary || '');
      setTargetRoles((data.target_roles || []).join(', '));
      setTargetLocations((data.target_locations || []).join(', '));
      setSkills((data.skills || []).map((s) => s.name));
      setProjects(data.projects || []);
      setExperiences(data.experiences || []);
    } catch (err: unknown) {
      const e = err as Error;
      showToast(`Không thể tải hồ sơ: ${e.message}`, 'error');
    } finally {
      setLoading(false);
    }
  }, [isAuthenticated, showToast]);

  useEffect(() => {
    fetchProfile();
  }, [fetchProfile]);

  const handleSaveProfile = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    setSaving(true);
    try {
      const payload: Partial<CandidateProfile> = {
        full_name: fullName.trim(),
        headline: headline.trim(),
        email: email.trim(),
        phone: phone.trim(),
        location: location.trim(),
        summary: summary.trim(),
        target_roles: targetRoles
          .split(',')
          .map((s) => s.trim())
          .filter(Boolean),
        target_locations: targetLocations
          .split(',')
          .map((s) => s.trim())
          .filter(Boolean),
        skills: skills.map((name) => ({ name })),
        projects,
        experiences,
      };

      await profileApi.updateProfile(payload);
      await refreshCurrentUser();
      showToast('Thông tin hồ sơ ứng viên đã được lưu thành công!', 'success');
    } catch (err: unknown) {
      const error = err as Error;
      showToast(`Lưu hồ sơ thất bại: ${error.message}`, 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleSyncContext = async () => {
    setSyncing(true);
    try {
      showToast('Đang đồng bộ hồ sơ từ context file...', 'info');
      const res = await profileApi.syncProfileFromContext();
      showToast(
        `Đã đồng bộ ${res.skills_imported} kỹ năng, ${res.experiences_imported} kinh nghiệm, ${res.projects_imported} dự án!`,
        'success'
      );
      fetchProfile();
    } catch (err: unknown) {
      const error = err as Error;
      showToast(`Đồng bộ thất bại: ${error.message}`, 'error');
    } finally {
      setSyncing(false);
    }
  };

  const handleFileUpload = async (file: File) => {
    const MAX_FILE_SIZE = 10 * 1024 * 1024; // 10MB
    if (file.size > MAX_FILE_SIZE) {
      showToast('File quá lớn. Vui lòng chọn file nhỏ hơn 10MB.', 'error');
      return;
    }
    setUploading(true);
    try {
      showToast(`Đang trích xuất nội dung từ ${file.name}...`, 'info');
      await profileApi.uploadResumeFile(file);
      await fetchProfile();
      showToast('Đã trích xuất và nạp hồ sơ thành công!', 'success');
    } catch (err: unknown) {
      const error = err as Error;
      showToast(`Tải file thất bại: ${error.message}`, 'error');
    } finally {
      setUploading(false);
    }
  };

  const onDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragOver(false);
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      handleFileUpload(e.dataTransfer.files[0]);
    }
  };

  if (!isAuthenticated) {
    return (
      <div className="space-y-6">
        <PageHeader
          title="Hồ sơ ứng viên"
          description="Dữ liệu kỹ năng, kinh nghiệm và dự án làm nguồn tham chiếu duy nhất."
        />
        <EmptyState
          icon={<User className="w-6 h-6 text-primary" />}
          title="Yêu cầu Đăng nhập"
          description="Vui lòng đăng nhập để xem, chỉnh sửa và đồng bộ hóa hồ sơ năng lực của bạn."
          action={
            <Button variant="primary" size="sm" onClick={() => openAuthModal('login', 'profile')}>
              <LogIn className="w-3.5 h-3.5" />
              <span>Đăng nhập hoặc Đăng ký</span>
            </Button>
          }
        />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Hồ sơ Ứng viên (Single Source of Truth)"
        description="Dữ liệu lưu trữ tập trung và là nguồn tham chiếu duy nhất để hệ thống tạo CV tạo thiết kế chuẩn xác."
        actions={
          <div className="flex items-center gap-2">
            {isSuperuser && (
              <Button
                variant="outline"
                size="sm"
                onClick={handleSyncContext}
                loading={syncing}
                icon={<RefreshCw className="w-3.5 h-3.5" />}
              >
                <span>Đồng bộ từ Context</span>
              </Button>
            )}
            <Button
              variant="primary"
              size="sm"
              onClick={() => handleSaveProfile()}
              loading={saving}
              icon={<Save className="w-3.5 h-3.5" />}
            >
              <span>Lưu thay đổi</span>
            </Button>
          </div>
        }
      />

      {loading ? (
        <div className="py-16 flex flex-col items-center justify-center gap-3 text-text-muted">
          <Loader2 className="w-7 h-7 text-primary animate-spin" />
          <p className="text-sm font-medium">Đang tải dữ liệu hồ sơ ứng viên...</p>
        </div>
      ) : (
        <div className="space-y-6">
          {/* Section 1: Resume Upload Dropzone */}
          <Card>
            <CardHeader>
              <CardTitle>Tải lên Hồ sơ gốc (PDF, TeX, YAML, Markdown)</CardTitle>
              <CardDescription>
                Hệ thống tự động trích xuất cấu trúc thông tin, danh sách kỹ năng, dự án và kinh nghiệm để nạp vào DB.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <input
                ref={fileInputRef}
                type="file"
                accept=".pdf,.tex,.yaml,.yml,.md,.txt"
                className="hidden"
                onChange={(e) => {
                  if (e.target.files && e.target.files.length > 0) {
                    handleFileUpload(e.target.files[0]);
                  }
                }}
              />

              <div
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragOver(true);
                }}
                onDragLeave={() => setDragOver(false)}
                onDrop={onDrop}
                onClick={() => fileInputRef.current?.click()}
                className={`p-6 sm:p-8 rounded-lg border-2 border-dashed text-center cursor-pointer transition-all ${
                  dragOver
                    ? 'border-primary bg-primary-50/50'
                    : 'border-border hover:border-primary/60 hover:bg-surface-2'
                }`}
              >
                {uploading ? (
                  <div className="flex flex-col items-center gap-2 text-primary py-2">
                    <Loader2 className="w-8 h-8 animate-spin" />
                    <span className="text-sm font-medium">Đang tải lên và phân tích tài liệu...</span>
                  </div>
                ) : (
                  <div className="flex flex-col items-center gap-2">
                    <div className="w-12 h-12 rounded-xl bg-surface-muted text-text-muted flex items-center justify-center mb-1">
                      <UploadCloud className="w-6 h-6" />
                    </div>
                    <p className="text-sm font-semibold text-text-primary">
                      Kéo thả tệp tin hồ sơ hoặc nhấn vào đây để tải lên
                    </p>
                    <p className="text-xs text-text-muted">
                      Định dạng hỗ trợ: <strong className="text-text-secondary">.PDF, .TeX, .YAML, .MD, .TXT</strong> (Tối đa 10MB)
                    </p>
                  </div>
                )}
              </div>
            </CardContent>
          </Card>

          {/* Section 2: Candidate Info Form */}
          <form onSubmit={handleSaveProfile}>
            <Card>
              <CardHeader>
                <CardTitle>Thông tin năng lực & Định hướng</CardTitle>
                <CardDescription>
                  Dữ liệu được dùng làm bằng chứng (Fact) đối soát chống ảo giác trong mọi phiên tạo hồ sơ.
                </CardDescription>
              </CardHeader>

              <CardContent className="space-y-4">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <Input
                    label="Họ và tên ứng viên"
                    placeholder="Nguyễn Văn A"
                    required
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                  />
                  <Input
                    label="Chức danh / Định hướng chuyên môn"
                    placeholder="Backend Developer / DevOps Engineer"
                    value={headline}
                    onChange={(e) => setHeadline(e.target.value)}
                  />
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <Input
                    type="email"
                    label="Email liên hệ"
                    placeholder="name@domain.com"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                  />
                  <Input
                    type="tel"
                    label="Số điện thoại"
                    placeholder="+84 901 234 567"
                    value={phone}
                    onChange={(e) => setPhone(e.target.value)}
                  />
                </div>

                <Input
                  label="Địa điểm cư trú"
                  placeholder="TP. Hồ Chí Minh, Việt Nam"
                  value={location}
                  onChange={(e) => setLocation(e.target.value)}
                />

                <Input
                  label="Vị trí mục tiêu (Phân cách bằng dấu phẩy)"
                  placeholder="Backend Developer, DevOps Engineer, Golang Engineer"
                  value={targetRoles}
                  onChange={(e) => setTargetRoles(e.target.value)}
                  helperText="Các từ khóa này được dùng để lọc và tăng điểm ưu tiên khi đối soát JD."
                />

                <Input
                  label="Khu vực làm việc mong muốn (Phân cách bằng dấu phẩy)"
                  placeholder="Ho Chi Minh City, Remote, Ha Noi"
                  value={targetLocations}
                  onChange={(e) => setTargetLocations(e.target.value)}
                />

                <div className="space-y-1.5">
                  <label htmlFor="prof-summary" className="block text-xs font-semibold text-text-primary">
                    Tóm tắt năng lực & Mục tiêu nghề nghiệp
                  </label>
                  <textarea
                    id="prof-summary"
                    rows={5}
                    value={summary}
                    onChange={(e) => setSummary(e.target.value)}
                    placeholder="Tóm tắt ngắn gọn năng lực cốt lõi, kinh nghiệm nổi bật và định hướng công việc..."
                    className="w-full p-3 bg-surface border border-border rounded-md text-xs sm:text-sm font-sans leading-relaxed placeholder:text-text-muted/60 focus:outline-none focus:border-primary focus:ring-1 focus:ring-primary"
                  />
                </div>
              </CardContent>

              <CardFooter className="justify-end">
                <Button
                  type="submit"
                  variant="primary"
                  size="sm"
                  loading={saving}
                  icon={<Save className="w-3.5 h-3.5" />}
                >
                  <span>Lưu thông tin hồ sơ</span>
                </Button>
              </CardFooter>
            </Card>
          </form>

          {/* Section 3: Synced Skills, Projects & Experiences (Single Source of Truth preview) */}
          {profileData && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
              <Card>
                <CardHeader>
                  <CardTitle>Kỹ năng đã trích xuất ({skills.length})</CardTitle>
                  <CardDescription>
                    Danh sách kỹ năng lưu trong PostgreSQL dùng cho thuật toán so khớp 7 chỉ số. Thêm/xóa trực tiếp bên dưới.
                  </CardDescription>
                </CardHeader>
                <CardContent>
                  <div className="flex flex-wrap gap-1.5 mb-3">
                    {skills.map((skill, idx) => (
                      <span
                        key={`skill-${idx}`}
                        className="inline-flex items-center gap-1.5 text-xs px-2.5 py-1 rounded-md bg-surface-2 border border-border text-text-primary font-medium"
                      >
                        {skill}
                        <button
                          type="button"
                          onClick={() => setSkills((prev) => prev.filter((_, i) => i !== idx))}
                          className="w-3 h-3 rounded-full border border-border text-text-muted hover:bg-danger hover:text-white hover:border-danger transition-colors"
                          aria-label={`Xóa kỹ năng ${skill}`}
                        >
                          <X className="w-2.5 h-2.5" />
                        </button>
                      </span>
                    ))}
                    {skills.length === 0 && (
                      <p className="text-xs text-text-muted">Chưa có kỹ năng nào. Hãy tải lên CV hoặc nhập thủ công.</p>
                    )}
                  </div>
                  <div className="flex gap-2">
                    <Input
                      placeholder="Nhập kỹ năng (ví dụ: TypeScript, AWS, Docker)..."
                      value={newSkill}
                      onChange={(e) => setNewSkill(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') {
                          e.preventDefault();
                          const name = newSkill.trim();
                          if (name && !skills.includes(name)) setSkills((prev) => [...prev, name]);
                          setNewSkill('');
                        }
                      }}
                    />
                    <Button
                      size="sm"
                      onClick={() => {
                        const name = newSkill.trim();
                        if (name && !skills.includes(name)) setSkills((prev) => [...prev, name]);
                        setNewSkill('');
                      }}
                    >
                      Thêm
                    </Button>
                  </div>
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle>
                    Dự án &amp; Kinh nghiệm ({projects.length + experiences.length})
                  </CardTitle>
                  <CardDescription>
                    Bằng chứng thực tế dùng làm nguồn chống ảo giác khi tạo thiết kế CV. Nhấn "Sửa" để chỉnh sửa inline.
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-3">
                  <div className="space-y-2">
                    <h5 className="text-xs font-semibold text-text-primary uppercase tracking-wider">Dự án</h5>
                    {projects.length > 0 ? (
                      projects.map((proj, idx) => {
                        const editing = editingProjIdx === idx;
                        return (
                          <div key={`proj-${idx}`} className="p-3 rounded-lg bg-surface-2 border border-border space-y-2">
                            {editing ? (
                              <div className="space-y-2">
                                <Input
                                  value={projDraft?.name ?? proj.name}
                                  onChange={(e) => setProjDraft({ ...projDraft!, name: e.target.value })}
                                  placeholder="Tên dự án"
                                />
                                <Input
                                  value={projDraft?.role ?? proj.role ?? ''}
                                  onChange={(e) => setProjDraft({ ...projDraft!, role: e.target.value })}
                                  placeholder="Vai trò"
                                />
                                <textarea
                                  value={projDraft?.description ?? proj.description ?? ''}
                                  onChange={(e) => setProjDraft({ ...projDraft!, description: e.target.value })}
                                  rows={2}
                                  className="w-full p-2 bg-surface border border-border rounded text-xs text-text-primary"
                                  placeholder="Mô tả"
                                />
                                <div className="flex gap-2">
                                  <Button size="xs" variant="primary" onClick={() => {
                                    const next = [...projects];
                                    next[idx] = { ...proj, ...projDraft! };
                                    setProjects(next);
                                    setEditingProjIdx(null);
                                  }}>
                                    Lưu
                                  </Button>
                                  <Button size="xs" variant="outline" onClick={() => {
                                    setProjDraft(null);
                                    setEditingProjIdx(null);
                                  }}>
                                    Hủy
                                  </Button>
                                </div>
                              </div>
                            ) : (
                              <>
                                <div className="flex items-start justify-between gap-2">
                                  <div className="min-w-0 flex-1">
                                    <div className="text-sm font-semibold text-text-primary truncate">{proj.name}</div>
                                    {proj.role && <div className="text-xs text-primary font-medium">{proj.role}</div>}
                                  </div>
                                  <Button size="xs" onClick={() => {
                                    setProjDraft({ name: proj.name, role: proj.role ?? '', description: proj.description ?? '' });
                                    setEditingProjIdx(idx);
                                  }}>
                                    Sửa
                                  </Button>
                                </div>
                                {proj.description && <p className="text-xs text-text-secondary line-clamp-2">{proj.description}</p>}
                              </>
                            )}
                          </div>
                        );
                      })
                    ) : (
                      <p className="text-xs text-text-muted">Chưa có dự án nào.</p>
                    )}
                  </div>

                  <div className="space-y-2 pt-3 border-t border-border">
                    <h5 className="text-xs font-semibold text-text-primary uppercase tracking-wider">Kinh nghiệm làm việc</h5>
                    {experiences.length > 0 ? (
                      experiences.map((exp, idx) => {
                        const editing = editingExpIdx === idx;
                        return (
                          <div key={`exp-${idx}`} className="p-3 rounded-lg bg-surface-2 border border-border space-y-2">
                            {editing ? (
                              <div className="space-y-2">
                                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                                  <Input
                                    value={expDraft?.company ?? exp.company}
                                    onChange={(e) => setExpDraft({ ...expDraft!, company: e.target.value })}
                                    placeholder="Công ty"
                                  />
                                  <Input
                                    value={expDraft?.role ?? exp.role}
                                    onChange={(e) => setExpDraft({ ...expDraft!, role: e.target.value })}
                                    placeholder="Vai trò"
                                  />
                                </div>
                                <Input
                                  value={expDraft?.start_date ?? exp.start_date ?? ''}
                                  onChange={(e) => setExpDraft({ ...expDraft!, start_date: e.target.value })}
                                  placeholder="Ngày bắt đầu"
                                />
                                <Input
                                  value={expDraft?.end_date ?? exp.end_date ?? ''}
                                  onChange={(e) => setExpDraft({ ...expDraft!, end_date: e.target.value })}
                                  placeholder="Ngày kết thúc (trống nếu hiện tại)"
                                />
                                <textarea
                                  value={expDraft?.description ?? exp.description ?? ''}
                                  onChange={(e) => setExpDraft({ ...expDraft!, description: e.target.value })}
                                  rows={2}
                                  className="w-full p-2 bg-surface border border-border rounded text-xs text-text-primary"
                                  placeholder="Mô tả"
                                />
                                <div className="flex gap-2">
                                  <Button size="xs" variant="primary" onClick={() => {
                                    const next = [...experiences];
                                    next[idx] = { ...exp, ...expDraft! };
                                    setExperiences(next);
                                    setEditingExpIdx(null);
                                  }}>
                                    Lưu
                                  </Button>
                                  <Button size="xs" variant="outline" onClick={() => {
                                    setExpDraft(null);
                                    setEditingExpIdx(null);
                                  }}>
                                    Hủy
                                  </Button>
                                </div>
                              </div>
                            ) : (
                              <>
                                <div className="flex items-start justify-between gap-2">
                                  <div className="min-w-0 flex-1">
                                    <div className="text-sm font-semibold text-text-primary truncate">
                                      {exp.role} — {exp.company}
                                    </div>
                                  </div>
                                  <Button size="xs" onClick={() => {
                                    setExpDraft({ company: exp.company, role: exp.role, start_date: exp.start_date ?? '', end_date: exp.end_date ?? '', description: exp.description ?? '' });
                                    setEditingExpIdx(idx);
                                  }}>
                                    Sửa
                                  </Button>
                                </div>
                                {exp.description && <p className="text-xs text-text-secondary line-clamp-2">{exp.description}</p>}
                              </>
                            )}
                          </div>
                        );
                      })
                    ) : (
                      <p className="text-xs text-text-muted">Chưa có kinh nghiệm làm việc nào.</p>
                    )}
                  </div>

                  {projects.length === 0 && experiences.length === 0 && (
                    <p className="text-xs text-text-muted">Chưa có dữ liệu dự án hoặc kinh nghiệm làm việc.</p>
                  )}
                </CardContent>
              </Card>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
