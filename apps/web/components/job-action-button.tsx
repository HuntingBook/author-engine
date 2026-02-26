'use client';

import { useEffect, useRef, useState } from 'react';
import { useToast } from '@/components/toast-provider';
import { statusLabel } from '@/lib/status';

export function JobActionButton({
  label,
  path,
  payload,
  disabled,
  loadingLabel,
  className,
  onSuccess
}: {
  label: string;
  path: string;
  payload?: Record<string, unknown>;
  disabled?: boolean;
  loadingLabel?: string;
  className?: string;
  onSuccess?: (data: Record<string, unknown>) => void;
}) {
  const [loading, setLoading] = useState(false);
  const [scanProgress, setScanProgress] = useState<{
    status?: string;
    message?: string;
    totalCourses?: number;
    scannedCourses?: number;
  } | null>(null);
  const scanPollerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const { pushToast } = useToast();
  const isScanAction = path === '/api/scan';

  useEffect(() => {
    return () => {
      if (scanPollerRef.current) {
        clearInterval(scanPollerRef.current);
        scanPollerRef.current = null;
      }
    };
  }, []);

  async function pullScanProgress() {
    if (!isScanAction) return;
    try {
      const res = await fetch('/api/scan/progress', { cache: 'no-store' });
      if (!res.ok) return;
      const data = (await res.json()) as {
        status?: string;
        message?: string;
        totalCourses?: number;
        scannedCourses?: number;
      };
      setScanProgress(data);
    } catch {
      // ignore polling errors
    }
  }

  function startScanProgressPolling() {
    if (!isScanAction) return;
    if (scanPollerRef.current) {
      clearInterval(scanPollerRef.current);
      scanPollerRef.current = null;
    }
    void pullScanProgress();
    scanPollerRef.current = setInterval(() => {
      void pullScanProgress();
    }, 1000);
  }

  function stopScanProgressPolling() {
    if (scanPollerRef.current) {
      clearInterval(scanPollerRef.current);
      scanPollerRef.current = null;
    }
  }

  function successMessage(pathname: string, data: Record<string, unknown>) {
    const jobId = data.jobId || data.id;
    if (typeof jobId === 'string' && jobId.length > 0) {
      return `任务已提交：${jobId}`;
    }

    if (pathname === '/api/scan') {
      const categories = Number(data.categories ?? 0);
      const courses = Number(data.courses ?? 0);
      const sections = Number(data.sections ?? 0);
      const lectures = Number(data.lectures ?? 0);
      return `扫描完成：${categories} 分类 / ${courses} 课程 / ${sections} 章 / ${lectures} 节`;
    }

    const status = data.status;
    if (typeof status === 'string' && status.length > 0) {
      return `操作成功：${statusLabel(status)}`;
    }

    const message = data.message;
    if (typeof message === 'string' && message.length > 0) {
      return message;
    }

    return '操作成功';
  }

  async function onClick() {
    if (isScanAction) {
      setScanProgress(null);
      startScanProgressPolling();
    }
    setLoading(true);
    try {
      const response = await fetch(path, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json'
        },
        body: payload ? JSON.stringify(payload) : undefined
      });

      if (!response.ok) {
        let message = '请求失败';
        try {
          const data = (await response.json()) as { detail?: string; error?: string };
          message = data.detail || data.error || message;
        } catch {
          message = await response.text();
        }
        throw new Error(message);
      }

      const data = (await response.json()) as Record<string, unknown>;
      if (typeof window !== 'undefined') {
        window.dispatchEvent(
          new CustomEvent('mlbook:job-submitted', {
            detail: {
              path,
              jobId: data.jobId || data.id || null,
              status: data.status || null
            }
          })
        );
      }
      pushToast({
        tone: 'success',
        title: successMessage(path, data)
      });
      onSuccess?.(data);
    } catch (error) {
      const message = error instanceof Error ? error.message : '请求失败';
      pushToast({
        tone: 'error',
        title: '操作失败',
        description: message
      });
    } finally {
      stopScanProgressPolling();
      setLoading(false);
    }
  }

  function renderLoadingLabel() {
    if (!isScanAction) {
      return loadingLabel || '提交中...';
    }
    const scannedCourses = Number(scanProgress?.scannedCourses ?? 0);
    const totalCourses = Number(scanProgress?.totalCourses ?? 0);
    const percent = totalCourses > 0
      ? Math.min(99, Math.round((scannedCourses / totalCourses) * 100))
      : null;
    if (percent !== null) {
      return `扫描中 ${percent}%（${scannedCourses}/${totalCourses} 课程）`;
    }
    return scanProgress?.message || '扫描中...';
  }

  return (
    <button onClick={onClick} disabled={loading || disabled} className={className || 'ghost-btn'} type="button">
      {loading ? renderLoadingLabel() : label}
    </button>
  );
}
