import { NextResponse } from 'next/server';
import { cookies, headers } from 'next/headers';

const ORCHESTRATOR_BASE_URL =
  process.env.ORCHESTRATOR_BASE_URL || 'http://localhost:8080';
const ORCHESTRATOR_TIMEOUT_MS = Number(process.env.ORCHESTRATOR_TIMEOUT_MS || '15000');

async function buildForwardHeaders(
  extra?: Record<string, string>
): Promise<Record<string, string>> {
  const cookieStore = await cookies();
  const requestHeaders = await headers();
  const accessToken = cookieStore.get('access_token')?.value;
  const authHeader = requestHeaders.get('authorization');

  const result: Record<string, string> = {
    ...(extra || {})
  };

  if (authHeader) {
    result.Authorization = authHeader;
  } else if (accessToken) {
    result.Authorization = `Bearer ${accessToken}`;
  }

  return result;
}

function extractErrorMessage(json: unknown, status: number): string {
  const payload = (json && typeof json === 'object' ? json : {}) as Record<string, unknown>;
  const candidate = payload.detail ?? payload.error;
  if (typeof candidate === 'string' && candidate.trim()) return candidate;
  if (candidate && typeof candidate === 'object') {
    const detailObj = candidate as Record<string, unknown>;
    const reason = detailObj.permissionDeniedReason;
    if (typeof reason === 'string' && reason.trim()) return reason;
    const message = detailObj.message;
    if (typeof message === 'string' && message.trim()) return message;
  }
  return `Orchestrator request failed (${status})`;
}

async function fetchWithTimeout(url: string, init: RequestInit) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), ORCHESTRATOR_TIMEOUT_MS);
  try {
    return await fetch(url, {
      ...init,
      signal: controller.signal
    });
  } finally {
    clearTimeout(timer);
  }
}

export async function proxyPost(path: string, payload?: unknown) {
  try {
    const authHeaders = await buildForwardHeaders({ 'Content-Type': 'application/json' });
    const res = await fetchWithTimeout(`${ORCHESTRATOR_BASE_URL}${path}`, {
      method: 'POST',
      headers: authHeaders,
      body: payload ? JSON.stringify(payload) : undefined,
      cache: 'no-store'
    });

    const text = await res.text();
    let json: unknown = null;
    try {
      json = text ? JSON.parse(text) : {};
    } catch {
      json = { detail: text || 'upstream returned non-json response' };
    }

    if (!res.ok) {
      const error = extractErrorMessage(json, res.status);
      return NextResponse.json({ error }, { status: res.status });
    }

    return NextResponse.json(json);
  } catch (error) {
    if (error instanceof Error && error.name === 'AbortError') {
      return NextResponse.json(
        {
          error: `请求超时（>${Math.floor(ORCHESTRATOR_TIMEOUT_MS / 1000)}s），请检查 orchestrator-api 状态与数据库连接。`
        },
        { status: 504 }
      );
    }
    return NextResponse.json(
      {
        error:
          'Orchestrator 未连接（http://localhost:8080）。请先启动后端服务后再执行该操作。'
      },
      { status: 503 }
    );
  }
}

export async function proxyGet(path: string) {
  try {
    const authHeaders = await buildForwardHeaders();
    const res = await fetchWithTimeout(`${ORCHESTRATOR_BASE_URL}${path}`, {
      method: 'GET',
      headers: authHeaders,
      cache: 'no-store'
    });

    const text = await res.text();
    let json: unknown = null;
    try {
      json = text ? JSON.parse(text) : {};
    } catch {
      json = { detail: text || 'upstream returned non-json response' };
    }

    if (!res.ok) {
      const error = extractErrorMessage(json, res.status);
      return NextResponse.json({ error }, { status: res.status });
    }

    return NextResponse.json(json);
  } catch (error) {
    if (error instanceof Error && error.name === 'AbortError') {
      return NextResponse.json(
        {
          error: `请求超时（>${Math.floor(ORCHESTRATOR_TIMEOUT_MS / 1000)}s），请检查 orchestrator-api 状态与数据库连接。`
        },
        { status: 504 }
      );
    }
    return NextResponse.json(
      {
        error:
          'Orchestrator 未连接（http://localhost:8080）。请先启动后端服务后再执行该操作。'
      },
      { status: 503 }
    );
  }
}

export async function proxyDownload(path: string) {
  try {
    const authHeaders = await buildForwardHeaders();
    const res = await fetchWithTimeout(`${ORCHESTRATOR_BASE_URL}${path}`, {
      method: 'GET',
      headers: authHeaders,
      cache: 'no-store'
    });

    if (!res.ok) {
      const text = await res.text();
      let message = `Orchestrator request failed (${res.status})`;
      try {
        const json = text ? JSON.parse(text) : {};
        message = extractErrorMessage(json, res.status);
      } catch {
        message = text || message;
      }
      return NextResponse.json({ error: message }, { status: res.status });
    }

    const payload = await res.arrayBuffer();
    const headers = new Headers();
    const contentType = res.headers.get('content-type');
    const contentDisposition = res.headers.get('content-disposition');
    if (contentType) {
      headers.set('content-type', contentType);
    }
    if (contentDisposition) {
      headers.set('content-disposition', contentDisposition);
    }
    return new NextResponse(payload, { status: 200, headers });
  } catch (error) {
    if (error instanceof Error && error.name === 'AbortError') {
      return NextResponse.json(
        {
          error: `请求超时（>${Math.floor(ORCHESTRATOR_TIMEOUT_MS / 1000)}s），请检查 orchestrator-api 状态与数据库连接。`
        },
        { status: 504 }
      );
    }
    return NextResponse.json(
      {
        error:
          'Orchestrator 未连接（http://localhost:8080）。请先启动后端服务后再执行该操作。'
      },
      { status: 503 }
    );
  }
}

export async function proxyPut(path: string, payload?: unknown, headers?: Record<string, string>) {
  try {
    const authHeaders = await buildForwardHeaders({
      'Content-Type': 'application/json',
      ...(headers || {})
    });
    const res = await fetchWithTimeout(`${ORCHESTRATOR_BASE_URL}${path}`, {
      method: 'PUT',
      headers: authHeaders,
      body: payload ? JSON.stringify(payload) : undefined,
      cache: 'no-store'
    });

    const text = await res.text();
    let json: unknown = null;
    try {
      json = text ? JSON.parse(text) : {};
    } catch {
      json = { detail: text || 'upstream returned non-json response' };
    }

    if (!res.ok) {
      const error = extractErrorMessage(json, res.status);
      return NextResponse.json({ error }, { status: res.status });
    }

    return NextResponse.json(json);
  } catch (error) {
    if (error instanceof Error && error.name === 'AbortError') {
      return NextResponse.json(
        {
          error: `请求超时（>${Math.floor(ORCHESTRATOR_TIMEOUT_MS / 1000)}s），请检查 orchestrator-api 状态与数据库连接。`
        },
        { status: 504 }
      );
    }
    return NextResponse.json(
      {
        error:
          'Orchestrator 未连接（http://localhost:8080）。请先启动后端服务后再执行该操作。'
      },
      { status: 503 }
    );
  }
}

export async function proxyPatch(path: string, payload?: unknown) {
  try {
    const authHeaders = await buildForwardHeaders({
      'Content-Type': 'application/json'
    });
    const res = await fetchWithTimeout(`${ORCHESTRATOR_BASE_URL}${path}`, {
      method: 'PATCH',
      headers: authHeaders,
      body: payload ? JSON.stringify(payload) : undefined,
      cache: 'no-store'
    });

    const text = await res.text();
    let json: unknown = null;
    try {
      json = text ? JSON.parse(text) : {};
    } catch {
      json = { detail: text || 'upstream returned non-json response' };
    }
    if (!res.ok) {
      const error = extractErrorMessage(json, res.status);
      return NextResponse.json({ error }, { status: res.status });
    }
    return NextResponse.json(json);
  } catch (error) {
    if (error instanceof Error && error.name === 'AbortError') {
      return NextResponse.json(
        {
          error: `请求超时（>${Math.floor(ORCHESTRATOR_TIMEOUT_MS / 1000)}s），请检查 orchestrator-api 状态与数据库连接。`
        },
        { status: 504 }
      );
    }
    return NextResponse.json(
      {
        error:
          'Orchestrator 未连接（http://localhost:8080）。请先启动后端服务后再执行该操作。'
      },
      { status: 503 }
    );
  }
}

export async function proxyDelete(path: string) {
  try {
    const authHeaders = await buildForwardHeaders();
    const res = await fetchWithTimeout(`${ORCHESTRATOR_BASE_URL}${path}`, {
      method: 'DELETE',
      headers: authHeaders,
      cache: 'no-store'
    });

    const text = await res.text();
    let json: unknown = null;
    try {
      json = text ? JSON.parse(text) : {};
    } catch {
      json = { detail: text || 'upstream returned non-json response' };
    }
    if (!res.ok) {
      const error = extractErrorMessage(json, res.status);
      return NextResponse.json({ error }, { status: res.status });
    }
    return NextResponse.json(json);
  } catch (error) {
    if (error instanceof Error && error.name === 'AbortError') {
      return NextResponse.json(
        {
          error: `请求超时（>${Math.floor(ORCHESTRATOR_TIMEOUT_MS / 1000)}s），请检查 orchestrator-api 状态与数据库连接。`
        },
        { status: 504 }
      );
    }
    return NextResponse.json(
      {
        error:
          'Orchestrator 未连接（http://localhost:8080）。请先启动后端服务后再执行该操作。'
      },
      { status: 503 }
    );
  }
}
