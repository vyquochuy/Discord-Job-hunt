import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { ApiClient, extractErrorMessage } from '../client';

describe('extractErrorMessage', () => {
  it('returns string errors directly and rejects [object Object]', () => {
    expect(extractErrorMessage('Lỗi kết nối')).toBe('Lỗi kết nối');
    expect(extractErrorMessage('[object Object]', 'Fallback')).toBe('Fallback');
  });

  it('extracts message from Error instances', () => {
    expect(extractErrorMessage(new Error('Token không hợp lệ'))).toBe('Token không hợp lệ');
    expect(extractErrorMessage(new Error('[object Object]'), 'Lỗi mặc định')).toBe('Lỗi mặc định');
  });

  it('extracts FastAPI string and validation array details without [object Object]', () => {
    expect(extractErrorMessage({ detail: 'Không tìm thấy hồ sơ' })).toBe('Không tìm thấy hồ sơ');
    expect(
      extractErrorMessage({
        detail: [
          { loc: ['body', 'email'], msg: 'value is not a valid email address' },
          { loc: ['body', 'password'], msg: 'field required' },
        ],
      })
    ).toBe('email: value is not a valid email address; password: field required');
    expect(extractErrorMessage({ detail: { message: 'Nested error' } })).toBe('Nested error');
    expect(extractErrorMessage({})).not.toContain('[object Object]');
  });
});

describe('ApiClient', () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    localStorage.clear();
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it('uses a Promise Mutex so concurrent 401 responses trigger /auth/refresh only once', async () => {
    const api = new ApiClient();
    api.setTokens('expired-access', 'valid-refresh');

    let refreshCount = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith('/auth/refresh')) {
        refreshCount += 1;
        await new Promise((r) => setTimeout(r, 20));
        return new Response(
          JSON.stringify({ access_token: 'new-access', refresh_token: 'new-refresh' }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        );
      }

      const authHeader = (init?.headers as Record<string, string>)?.Authorization;
      if (authHeader === 'Bearer expired-access') {
        return new Response(JSON.stringify({ detail: 'Expired' }), {
          status: 401,
          headers: { 'Content-Type': 'application/json' },
        });
      }

      return new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });

    globalThis.fetch = fetchMock as typeof fetch;

    const [res1, res2] = await Promise.all([
      api.get<{ ok: boolean }>('/jobs'),
      api.get<{ ok: boolean }>('/matches'),
    ]);

    expect(res1.ok).toBe(true);
    expect(res2.ok).toBe(true);
    expect(refreshCount).toBe(1);
    expect(api.getToken()).toBe('new-access');
  });

  it('throws a single clean 401 error and notifies authExpired once when refresh fails', async () => {
    const api = new ApiClient();
    api.setTokens('expired-access', 'bad-refresh');

    const expiredListener = vi.fn();
    api.onAuthExpired(expiredListener);

    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith('/auth/refresh')) {
        return new Response(JSON.stringify({ detail: 'Refresh expired' }), {
          status: 401,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response(JSON.stringify({ detail: 'Unauthorized' }), {
        status: 401,
        headers: { 'Content-Type': 'application/json' },
      });
    }) as typeof fetch;

    await expect(api.get('/profile')).rejects.toMatchObject({
      status: 401,
      message: expect.stringContaining('Phiên đăng nhập'),
    });
    expect(expiredListener).toHaveBeenCalledTimes(1);
    expect(api.getToken()).toBeNull();
  });

  it('propagates caller AbortError immediately without retrying', async () => {
    const api = new ApiClient();
    const controller = new AbortController();
    const fetchMock = vi.fn(async () => {
      controller.abort();
      throw new DOMException('Aborted', 'AbortError');
    });
    globalThis.fetch = fetchMock as typeof fetch;

    await expect(api.get('/jobs', { signal: controller.signal })).rejects.toMatchObject({
      name: 'AbortError',
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('distinguishes internal TimeoutError from caller AbortError', async () => {
    const api = new ApiClient();
    const fetchMock = vi.fn(
      (_input: RequestInfo | URL, init?: RequestInit) =>
        new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => {
            reject(new DOMException('Aborted', 'AbortError'));
          });
        })
    );
    globalThis.fetch = fetchMock as typeof fetch;

    await expect(
      api.post('/matches/calculate-all', {}, { timeout: 15, maxRetries: 0 })
    ).rejects.toThrow(/thời gian chờ|Timeout/i);
  });
});
