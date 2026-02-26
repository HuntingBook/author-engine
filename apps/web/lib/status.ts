export type JobStatus =
  | 'QUEUED'
  | 'RUNNING'
  | 'PASSED'
  | 'FAILED'
  | 'NEEDS_REVIEW'
  | 'CANCELED'
  | 'READY';

const STATUS_LABELS: Record<JobStatus, string> = {
  QUEUED: '排队中',
  RUNNING: '执行中',
  PASSED: '已通过',
  FAILED: '失败',
  NEEDS_REVIEW: '待复核',
  CANCELED: '已取消',
  READY: '就绪'
};

export function normalizeStatus(status?: string | null): string {
  return String(status || '').trim().toUpperCase();
}

export function statusLabel(status?: string | null): string {
  const normalized = normalizeStatus(status);
  if (!normalized) {
    return '未知状态';
  }
  if (normalized in STATUS_LABELS) {
    return STATUS_LABELS[normalized as JobStatus];
  }
  return normalized;
}

export function statusLabelWithFallback(status?: string | null, fallback = '未知状态'): string {
  const normalized = normalizeStatus(status);
  if (!normalized) {
    return fallback;
  }
  return statusLabel(normalized);
}
