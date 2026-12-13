/**
 * Job Hunter Platform — Typed HTTP Client with Concurrency Mutex & Token Refresh
 */

import { resolveApiBaseUrl, getApiResolutionSource, isLocalDevEnvironment } from '../config/env';

export interface RequestOptions extends RequestInit {
  timeout?: number;
  maxRetries?: number;
  safeRetry?: boolean;
}

export type AuthExpiredListener = () => void;
export type BackendWakingListener = (detail: { attempt: number; maxAttempts: number; status?: number }) => void;
export type BackendReadyListener = () => void;

function formatFastApiDetail(rawDetail: unknown): string | null {
  if (typeof rawDetail === 'string' && rawDetail.trim()) {
    return rawDetail.trim();
  }
  if (Array.isArray(rawDetail) && rawDetail.length > 0) {
    const parts = rawDetail
      .map((item: unknown) => {
        if (typeof item === 'string') return item;
        if (item && typeof item === 'object') {
          const obj = item as { loc?: unknown[]; msg?: string };
          const field = Array.isArray(obj.loc) ? obj.loc.slice(-1)[0] : '';
          if (obj.msg) {
            return field ? `${String(field)}: ${obj.msg}` : obj.msg;
          }
          if (obj && typeof (item as { message?: unknown }).message === 'string') {
            return (item as { message: string }).message;
          }
        }
        return '';
      })
      .filter(Boolean);
    if (parts.length > 0) return parts.join('; ');
  }
  if (rawDetail && typeof rawDetail === 'object') {
    const nested = rawDetail as { message?: unknown; detail?: unknown; error?: unknown };
    if (typeof nested.message === 'string' && nested.message.trim()) return nested.message.trim();
    if (typeof nested.detail === 'string' && nested.detail.trim()) return nested.detail.trim();
    if (typeof nested.error === 'string' && nested.error.trim()) return nested.error.trim();
  }
  return null;
}

export function extractErrorMessage(
  err: unknown,
  fallback = 'Đã xảy ra lỗi. Vui lòng thử lại.'
): string {
  if (!err) return fallback;
  if (typeof err === 'string') {
    const trimmed = err.trim();
    return trimmed && trimmed !== '[object Object]' ? trimmed : fallback;
  }
  if (err instanceof Error) {
    const msg = (err.message || '').trim();
    if (msg && msg !== '[object Object]') return msg;
    const extra = err as Error & { detail?: unknown };
    const fromDetail = formatFastApiDetail(extra.detail);
    return fromDetail || fallback;
  }
  if (typeof err === 'object') {
    const obj = err as { detail?: unknown; message?: unknown; error?: unknown };
    const fromDetail = formatFastApiDetail(obj.detail);
    if (fromDetail) return fromDetail;
    if (typeof obj.message === 'string' && obj.message.trim() && obj.message !== '[object Object]') {
      return obj.message.trim();
    }
    if (typeof obj.error === 'string' && obj.error.trim()) {
      return obj.error.trim();
    }
  }
  return fallback;
}

export class ApiClient {
  private baseUrl: string;
  private token: string | null = null;
  private refreshToken: string | null = null;
  private refreshPromise: Promise<string> | null = null; // Invariant 1: Frontend Mutex Promise Queue

  private authExpiredListeners: Set<AuthExpiredListener> = new Set();
  private backendWakingListeners: Set<BackendWakingListener> = new Set();
  private backendReadyListeners: Set<BackendReadyListener> = new Set();

  constructor() {
    this.baseUrl = resolveApiBaseUrl();
    if (typeof localStorage !== 'undefined') {
      this.token = localStorage.getItem('jh_access_token');
      this.refreshToken = localStorage.getItem('jh_refresh_token');
    }
  }

  // --- Listener Management ---
  onAuthExpired(fn: AuthExpiredListener) {
    this.authExpiredListeners.add(fn);
    return () => this.authExpiredListeners.delete(fn);
  }

  onBackendWaking(fn: BackendWakingListener) {
    this.backendWakingListeners.add(fn);
    return () => this.backendWakingListeners.delete(fn);
  }

  onBackendReady(fn: BackendReadyListener) {
    this.backendReadyListeners.add(fn);
    return () => this.backendReadyListeners.delete(fn);
  }

  private notifyAuthExpired() {
    this.authExpiredListeners.forEach(fn => fn());
    if (typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('jh:auth_expired'));
    }
  }

  private notifyBackendWaking(detail: { attempt: number; maxAttempts: number; status?: number }) {
    this.backendWakingListeners.forEach(fn => fn(detail));
  }

  private notifyBackendReady() {
    this.backendReadyListeners.forEach(fn => fn());
  }

  // --- Base URL & Config ---
  getBaseUrl(): string {
    return this.baseUrl;
  }

  setBaseUrl(url?: string): string {
    if (url && typeof url === 'string' && url.trim()) {
      const cleaned = url.trim().replace(/\/+$/, '');
      this.baseUrl = cleaned;
      if (typeof localStorage !== 'undefined') {
        localStorage.setItem('jh_api_base', cleaned);
      }
    } else {
      if (typeof localStorage !== 'undefined') {
        localStorage.removeItem('jh_api_base');
      }
      this.baseUrl = resolveApiBaseUrl();
    }
    return this.baseUrl;
  }

  resetBaseUrl(): string {
    if (typeof localStorage !== 'undefined') {
      localStorage.removeItem('jh_api_base');
    }
    this.baseUrl = resolveApiBaseUrl();
    return this.baseUrl;
  }

  getResolutionSource(): string {
    return getApiResolutionSource();
  }

  // --- Token Management ---
  setTokens(accessToken: string | null, refreshToken: string | null = null) {
    this.token = accessToken;
    if (refreshToken !== undefined && refreshToken !== null) {
      this.refreshToken = refreshToken;
    }

    if (typeof localStorage !== 'undefined') {
      if (accessToken) {
        localStorage.setItem('jh_access_token', accessToken);
      } else {
        localStorage.removeItem('jh_access_token');
      }

      if (this.refreshToken) {
        localStorage.setItem('jh_refresh_token', this.refreshToken);
      } else if (refreshToken === null) {
        localStorage.removeItem('jh_refresh_token');
      }
    }
  }

  hasToken(): boolean {
    return !!this.token;
  }

  getToken(): string | null {
    return this.token;
  }

  getRefreshToken(): string | null {
    return this.refreshToken;
  }

  async logout(): Promise<void> {
    if (this.refreshToken) {
      try {
        await fetch(`${this.baseUrl}/auth/logout`, {
          method: 'POST',
          headers: this.getHeaders(),
          body: JSON.stringify({ refresh_token: this.refreshToken }),
        });
      } catch (_) {}
    }
    this.token = null;
    this.refreshToken = null;
    this.refreshPromise = null;
    if (typeof localStorage !== 'undefined') {
      localStorage.removeItem('jh_access_token');
      localStorage.removeItem('jh_refresh_token');
    }
  }

  async refreshAuthToken(): Promise<string> {
    // Invariant 1: Frontend Mutex ngăn chặn hoàn toàn duplicate refresh requests
    if (this.refreshPromise) {
      return this.refreshPromise;
    }

    if (!this.refreshToken) {
      throw new Error('No refresh token available');
    }

    this.refreshPromise = (async () => {
      try {
        const response = await fetch(`${this.baseUrl}/auth/refresh`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ refresh_token: this.refreshToken }),
        });

        if (!response.ok) {
          throw new Error(`Refresh failed with status ${response.status}`);
        }

        const data = await response.json();
        this.setTokens(data.access_token, data.refresh_token);
        return data.access_token as string;
      } catch (err) {
        this.token = null;
        this.refreshToken = null;
        if (typeof localStorage !== 'undefined') {
          localStorage.removeItem('jh_access_token');
          localStorage.removeItem('jh_refresh_token');
        }
        this.notifyAuthExpired();
        throw err;
      } finally {
        this.refreshPromise = null;
      }
    })();

    return this.refreshPromise;
  }

  private getHeaders(customHeaders: HeadersInit = {}): Record<string, string> {
    const headers: Record<string, string> = {
      'Content-Type': 'application/json',
      ...((customHeaders as Record<string, string>) || {}),
    };
    if (this.token) {
      headers['Authorization'] = `Bearer ${this.token}`;
    }
    return headers;
  }

  private async executeFetch(
    url: string,
    options: RequestOptions,
    headers: Record<string, string>,
    timeoutMs: number
  ): Promise<Response> {
    const controller = new AbortController();
    let timeoutId: ReturnType<typeof setTimeout> | null = null;
    let didTimeout = false;

    if (timeoutMs > 0) {
      timeoutId = setTimeout(() => {
        didTimeout = true;
        controller.abort();
      }, timeoutMs);
    }

    if (options.signal) {
      if (options.signal.aborted) {
        controller.abort();
      } else {
        options.signal.addEventListener('abort', () => controller.abort(), { once: true });
      }
    }

    try {
      const response = await fetch(url, {
        ...options,
        headers,
        signal: controller.signal,
      });
      return response;
    } catch (err: unknown) {
      // Caller-initiated abort (e.g. React unmount / tab switch) must propagate as AbortError without retry
      if (options.signal?.aborted && !didTimeout) {
        const abortErr = new Error('Request aborted by caller');
        abortErr.name = 'AbortError';
        throw abortErr;
      }
      if (didTimeout) {
        const timeoutErr = new Error('Yêu cầu hết thời gian chờ. Vui lòng thử lại sau giây lát.');
        timeoutErr.name = 'TimeoutError';
        throw timeoutErr;
      }
      throw err;
    } finally {
      if (timeoutId) clearTimeout(timeoutId);
    }
  }

  async request<T = unknown>(endpoint: string, options: RequestOptions = {}, isAuthRetry = false): Promise<T> {
    let url: string;
    if (endpoint.startsWith('http://') || endpoint.startsWith('https://')) {
      url = endpoint;
    } else {
      const cleanEndpoint = endpoint.startsWith('/') ? endpoint : `/${endpoint}`;
      url = `${this.baseUrl}${cleanEndpoint}`;
    }

    const method = (options.method || 'GET').toUpperCase();
    const isSafeMethod = ['GET', 'HEAD', 'OPTIONS'].includes(method);
    const canRetry = isSafeMethod || options.safeRetry === true;
    const maxRetries = canRetry ? (options.maxRetries !== undefined ? options.maxRetries : 2) : 0;
    const timeoutMs = options.timeout !== undefined ? options.timeout : 25000;

    let lastError: unknown = null;
    let hadTransientFailure = false;

    for (let attempt = 1; attempt <= 1 + maxRetries; attempt++) {
      const headers = this.getHeaders(options.headers);

      try {
        const response = await this.executeFetch(url, options, headers, timeoutMs);

        // 401 Unauthorized: Refresh Token Mutex Queue
        if (response.status === 401) {
          const isAuthEndpoint =
            endpoint.includes('/auth/login') ||
            endpoint.includes('/auth/register') ||
            endpoint.includes('/auth/refresh');

          if (!isAuthRetry && !isAuthEndpoint && this.refreshToken) {
            try {
              await this.refreshAuthToken();
              return await this.request<T>(endpoint, options, true);
            } catch (_) {
              const expiredErr = new Error('Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.') as Error & { status: number };
              expiredErr.status = 401;
              throw expiredErr;
            }
          } else {
            if (this.token || this.refreshToken) {
              this.token = null;
              this.refreshToken = null;
              if (typeof localStorage !== 'undefined') {
                localStorage.removeItem('jh_access_token');
                localStorage.removeItem('jh_refresh_token');
              }
              this.notifyAuthExpired();
            }
            if (!isAuthEndpoint) {
              const unauthErr = new Error('Phiên đăng nhập không hợp lệ hoặc đã hết hạn.') as Error & { status: number };
              unauthErr.status = 401;
              throw unauthErr;
            }
          }
        }

        // 502/503/504 Render / Cold start
        if ([502, 503, 504].includes(response.status)) {
          hadTransientFailure = true;
          if (attempt <= maxRetries) {
            this.notifyBackendWaking({
              attempt,
              maxAttempts: 1 + maxRetries,
              status: response.status,
            });
            const backoffMs = Math.min(1500 * Math.pow(2, attempt - 1), 5000);
            await new Promise(r => setTimeout(r, backoffMs));
            continue;
          }

          const isLocal = isLocalDevEnvironment();
          const msg = isLocal
            ? `Máy chủ Backend phản hồi lỗi ${response.status}. Vui lòng kiểm tra lại dịch vụ Backend local.`
            : 'Máy chủ đang khởi động lại. Vui lòng đợi trong giây lát và thử lại.';
          const err = new Error(msg);
          throw err;
        }

        if (!response.ok) {
          let errorMsg = `HTTP Error ${response.status}`;
          try {
            const errData = await response.json();
            const parsed = formatFastApiDetail(errData.detail ?? errData.message ?? errData);
            if (parsed) errorMsg = parsed;
          } catch (_) {}
          const appErr = new Error(errorMsg) as Error & { status: number };
          appErr.status = response.status;
          throw appErr;
        }

        if (hadTransientFailure) {
          this.notifyBackendReady();
        }

        const contentType = response.headers.get('content-type');
        if (contentType && contentType.includes('application/json')) {
          return (await response.json()) as T;
        }
        return (await response.text()) as unknown as T;
      } catch (err: unknown) {
        lastError = err;
        const error = err as Error & { status?: number };

        // Caller-initiated AbortError must never be retried or trigger waking toasts
        if (error.name === 'AbortError' || options.signal?.aborted) {
          throw error;
        }

        // 4xx app errors should not be retried
        if (error.status && error.status < 500) {
          throw error;
        }

        const isTimeout = error.name === 'TimeoutError';
        const isTransientNetwork =
          isTimeout ||
          error.name === 'TypeError' ||
          (error.message &&
            (error.message.includes('fetch') ||
              error.message.includes('network') ||
              error.message.includes('NetworkError') ||
              error.message.includes('Failed to fetch')));

        if (isTransientNetwork && canRetry && attempt <= maxRetries) {
          hadTransientFailure = true;
          this.notifyBackendWaking({ attempt, maxAttempts: 1 + maxRetries });
          const backoffMs = Math.min(1500 * Math.pow(2, attempt - 1), 5000);
          await new Promise(r => setTimeout(r, backoffMs));
          continue;
        }

        if (isTransientNetwork) {
          const isLocal = isLocalDevEnvironment();
          let friendlyMsg: string;
          if (isTimeout) {
            friendlyMsg = isLocal
              ? 'Tác vụ xử lý quá thời gian chờ (Timeout). Backend local vẫn đang chạy ngầm trong nền, vui lòng đợi ít phút rồi làm mới danh sách.'
              : 'Tác vụ mất nhiều thời gian hơn dự kiến (Timeout). Quá trình quét vẫn đang chạy ngầm trên máy chủ, vui lòng đợi ít phút rồi làm mới danh sách.';
          } else {
            friendlyMsg = isLocal
              ? 'Không thể kết nối đến máy chủ Backend local (http://localhost:8000). Vui lòng kiểm tra xem Backend FastAPI / Docker đã chạy chưa.'
              : 'Máy chủ đang khởi động lại. Vui lòng đợi trong giây lát và thử lại.';
          }
          throw new Error(friendlyMsg);
        }

        throw err;
      }
    }

    throw lastError || new Error('Yêu cầu không thành công');
  }

  get<T = unknown>(endpoint: string, options: RequestOptions = {}): Promise<T> {
    return this.request<T>(endpoint, { ...options, method: 'GET' });
  }

  /**
   * Tải dữ liệu nhị phân (PDF, tệp đính kèm) bằng Authorization header.
   * Không bao giờ đặt JWT trong query string; caller nhận Blob để tự tạo
   * object URL ngắn hạn (URL.createObjectURL) khi cần xem trước hoặc tải xuống.
   */
  async getBlob(endpoint: string, options: RequestOptions = {}, isAuthRetry = false): Promise<Blob> {
    const url =
      endpoint.startsWith('http://') || endpoint.startsWith('https://')
        ? endpoint
        : `${this.baseUrl}${endpoint.startsWith('/') ? endpoint : `/${endpoint}`}`;

    const headers = this.getHeaders(options.headers);
    delete headers['Content-Type'];

    const response = await this.executeFetch(
      url,
      { ...options, method: 'GET' },
      headers,
      options.timeout !== undefined ? options.timeout : 60000
    );

    if (response.status === 401 && !isAuthRetry && this.refreshToken) {
      await this.refreshAuthToken();
      return this.getBlob(endpoint, options, true);
    }

    if (!response.ok) {
      let message = `HTTP Error ${response.status}`;
      try {
        const data = await response.json();
        if (typeof data?.detail === 'string' && data.detail.trim()) {
          message = data.detail;
        }
      } catch (_) {}
      const err = new Error(message) as Error & { status: number };
      err.status = response.status;
      throw err;
    }

    return response.blob();
  }

  post<T = unknown>(endpoint: string, body?: unknown, options: RequestOptions = {}): Promise<T> {
    return this.request<T>(endpoint, {
      ...options,
      method: 'POST',
      body: body ? (typeof body === 'string' ? body : JSON.stringify(body)) : undefined,
    });
  }

  put<T = unknown>(endpoint: string, body?: unknown, options: RequestOptions = {}): Promise<T> {
    return this.request<T>(endpoint, {
      ...options,
      method: 'PUT',
      body: body ? (typeof body === 'string' ? body : JSON.stringify(body)) : undefined,
    });
  }

  patch<T = unknown>(endpoint: string, body?: unknown, options: RequestOptions = {}): Promise<T> {
    return this.request<T>(endpoint, {
      ...options,
      method: 'PATCH',
      body: body ? (typeof body === 'string' ? body : JSON.stringify(body)) : undefined,
    });
  }

  delete<T = unknown>(endpoint: string, options: RequestOptions = {}): Promise<T> {
    return this.request<T>(endpoint, { ...options, method: 'DELETE' });
  }
}

export const client = new ApiClient();
