import clsx from 'clsx';
import { normalizeStatus, statusLabel } from '@/lib/status';

export function StatusChip({ status }: { status: string }) {
  const normalized = normalizeStatus(status);

  return (
    <span
      className={clsx('status-chip', {
        queued: normalized === 'QUEUED',
        running: normalized === 'RUNNING',
        passed: normalized === 'PASSED',
        failed: normalized === 'FAILED',
        review: normalized === 'NEEDS_REVIEW',
        canceled: normalized === 'CANCELED',
        ready: normalized === 'READY'
      })}
    >
      {statusLabel(normalized)}
    </span>
  );
}
