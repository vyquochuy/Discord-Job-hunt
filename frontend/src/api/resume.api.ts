import { client } from './client';
import { TailoredResume, TailoredResumeSummary } from '../types/resume';

export function getTailoredResumes(): Promise<TailoredResumeSummary[]> {
  return client.get('/resumes');
}

export function getTailoredResumeById(resumeId: string): Promise<TailoredResume> {
  return client.get(`/resumes/${resumeId}`);
}

export function getTailoredResume(jobId: string): Promise<TailoredResume> {
  return client.get(`/resumes/job/${jobId}`);
}

export function tailorResume(
  jobId: string,
  forceRegenerate = false,
  customTone = 'professional_and_humble'
): Promise<TailoredResume> {
  return client.post(`/resumes/tailor/${jobId}`, {
    force_regenerate: forceRegenerate,
    custom_tone: customTone,
  });
}

export const createTailoredResume = tailorResume;

export function deleteTailoredResume(jobId: string): Promise<{ message: string }> {
  return client.delete(`/resumes/job/${jobId}`);
}

export function deleteTailoredResumeById(resumeId: string): Promise<{ message: string }> {
  return client.delete(`/resumes/${resumeId}`);
}

export function updateResumeLatex(resumeId: string, latexSource: string): Promise<TailoredResume> {
  return client.put(`/resumes/${resumeId}/tex`, {
    latex_source: latexSource,
  });
}

/**
 * Tải PDF qua Authorization header (không dùng ?token= trong URL).
 * Trả về Blob để UI tạo object URL cho iframe xem trước hoặc tải xuống.
 */
export async function getResumePdfBlob(resumeId: string, download = false): Promise<Blob> {
  return client.getBlob(`/resumes/${resumeId}/pdf?download=${download ? 'true' : 'false'}`, {
    timeout: 60000,
  });
}

export function buildResumePdfFilename(name?: string): string {
  const cleaned = (name || 'Resume')
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-zA-Z0-9_-]+/g, '_')
    .replace(/^_+|_+$/g, '');
  return `${cleaned || 'Resume'}.pdf`;
}

/** Tải PDF và kích hoạt download native, sau đó thu hồi object URL. */
export async function downloadResumePdf(resumeId: string, filename?: string): Promise<void> {
  const blob = await getResumePdfBlob(resumeId, true);
  const objectUrl = URL.createObjectURL(blob);
  try {
    const link = document.createElement('a');
    link.href = objectUrl;
    link.download = filename || buildResumePdfFilename();
    link.rel = 'noopener';
    document.body.appendChild(link);
    link.click();
    link.remove();
  } finally {
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
  }
}
