import { statusLabel } from '@/lib/status';

const RUN_TYPE_LABELS: Record<string, string> = {
  GENERATE_LECTURE: '单章生成',
  GENERATE_BATCH: '批量生成',
  EXPORT: '导出'
};

const STAGE_NODE_LABELS: Record<string, string> = {
  scheduler: '调度器',
  queue_dispatcher: '队列分发',
  queue_pending: '队列等待',
  queue_paused: '队列暂停',
  queue_canceled: '队列已取消',
  dag_orchestrator: 'DAG 编排器',
  dag_running: 'DAG 执行中',
  chief_editor: '总编调度',
  knowledge_parser: '知识解析',
  context_keeper: '上下文记忆',
  struct_designer: '结构设计',
  content_writer: '内容创作',
  pre_quality: '预质检',
  language_polisher: '语言精修',
  style_controller: '文风统一',
  quality_inspector: '质量终审',
  quality_gate: '质量门禁',
  formatter: '格式化输出',
  cache_hit: '缓存命中',
  cache_miss: '缓存回落',
  batch_dispatch: '批量分发',
  batch_subtask: '批量子任务',
  worker_error: '工作器错误',
  worker_lost: '工作器丢失',
  error_handler: '错误处理器',
  exporter: '导出器'
};

function normalizeKey(value?: string | null): string {
  return String(value || '')
    .trim()
    .replace(/[\s-]+/g, '_')
    .toLowerCase();
}

export function runTypeLabel(type?: string | null): string {
  const raw = String(type || '').trim();
  if (!raw) {
    return '未知任务';
  }
  return RUN_TYPE_LABELS[raw.toUpperCase()] || raw;
}

export function stageNodeLabel(value?: string | null): string {
  const raw = String(value || '').trim();
  if (!raw) {
    return '未知阶段';
  }
  return STAGE_NODE_LABELS[normalizeKey(raw)] || raw;
}

export function localizeSystemMessage(message?: string | null): string {
  const raw = String(message || '').trim();
  if (!raw) {
    return '-';
  }

  const createdPrefixes = ['任务已创建:', '任务开始:', 'Task created:', 'Task started:'];
  for (const prefix of createdPrefixes) {
    if (raw.startsWith(prefix)) {
      return `任务已创建：${runTypeLabel(raw.slice(prefix.length).trim())}`;
    }
  }

  const statusPrefixes = ['状态:', 'Status:'];
  for (const prefix of statusPrefixes) {
    if (raw.startsWith(prefix)) {
      return `状态：${statusLabel(raw.slice(prefix.length).trim())}`;
    }
  }

  if (/^cache hit:/i.test(raw)) {
    return '缓存命中：源内容未变化';
  }

  if (/^worker 执行失败:/i.test(raw)) {
    return `工作器执行失败：${raw.replace(/^worker 执行失败:\s*/i, '')}`;
  }

  const completedMatch = raw.match(/^([A-Za-z_]+)\s*执行完成$/);
  if (completedMatch) {
    return `${stageNodeLabel(completedMatch[1])} 执行完成`;
  }

  const stageLabel = stageNodeLabel(raw);
  if (stageLabel !== raw) {
    return stageLabel;
  }

  return raw;
}
