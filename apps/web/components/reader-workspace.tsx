'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { ReaderModeSwitcher } from '@/components/reader-mode-switcher';
import { AiSidecar } from '@/components/ai-sidecar';
import { DiffViewerPanel } from '@/components/diff-viewer-panel';
import { StatusChip } from '@/components/status-chip';
import { MarkdownViewer } from '@/components/markdown-viewer';
import { JobActionButton } from '@/components/job-action-button';
import { useToast } from '@/components/toast-provider';

const FONT_SCALE_STORAGE_KEY = 'mlbook.reader.markdown-font-scale';
const FONT_SCALE_MIN = 0.85;
const FONT_SCALE_MAX = 1.35;
const FONT_SCALE_STEP = 0.05;

type LectureData = {
  lectureId: string;
  status: string;
  fromCache: boolean;
  markdown: string | null;
  quality: {
    passed: boolean;
    score: number;
    issues: string[];
    hints: Array<{
      issue: string;
      snippet: string | null;
      locatable: boolean;
    }>;
    needsReview: boolean;
  } | null;
  cost: {
    tokenIn: number;
    tokenOut: number;
    estimatedUsd: number;
    modelProfile: string;
  } | null;
  generation: {
    versionNo: number | null;
    versionCreatedAt: string | null;
    lastGeneratedAt: string | null;
    lastRegeneratedAt: string | null;
    contentUpdatedAt: string | null;
  } | null;
};

type ReaderMode = 'read' | 'edit' | 'ai';

type SelectionRange = { start: number; end: number } | null;

function stripReaderLeadingTitles(markdown: string): string {
  const source = String(markdown || '');
  if (!source.trim()) {
    return source;
  }
  let output = source.replace(/^\s*##[^\n]*\n(?:\s*\n)*/m, '');
  output = output.replace(/^\s*###[^\n]*\n(?:\s*\n)*/m, '');
  return output.trimStart();
}

function formatDateTime(value?: string | null): string {
  if (!value) {
    return '-';
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return '-';
  }
  return date.toLocaleString('zh-CN', { hour12: false });
}

export function ReaderWorkspace({
  lecture,
  lectureId,
  lectureOrderNo
}: {
  lecture: LectureData;
  lectureId: string;
  lectureOrderNo?: number | null;
}) {
  const { pushToast } = useToast();
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const [mode, setMode] = useState<ReaderMode>('read');
  const [draftContent, setDraftContent] = useState(lecture.markdown || '');
  const [lastSavedContent, setLastSavedContent] = useState(lecture.markdown || '');
  const [selectedText, setSelectedText] = useState('');
  const [selectionRange, setSelectionRange] = useState<SelectionRange>(null);
  const [diffContent, setDiffContent] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [downloadingFormat, setDownloadingFormat] = useState<'pdf' | 'md' | null>(null);
  const [fontScale, setFontScale] = useState(0.9);

  const { data: liveLecture, refetch: refetchLecture } = useQuery({
    queryKey: ['lecture', lectureId, 'live'],
    queryFn: async () => {
      const res = await fetch(`/api/lectures/${lectureId}`, { cache: 'no-store' });
      if (!res.ok) {
        throw new Error('lecture fetch failed');
      }
      return (await res.json()) as LectureData;
    },
    initialData: lecture,
    refetchInterval: (query) => {
      const status = String(query.state.data?.status || '').toUpperCase();
      const hasMarkdown = Boolean(String(query.state.data?.markdown || '').trim());
      return status === 'QUEUED' || status === 'RUNNING' || !hasMarkdown ? 2_000 : 8_000;
    }
  });

  const currentLecture = liveLecture || lecture;
  const needsReview = currentLecture.quality?.needsReview;
  const reviewHints = useMemo(() => {
    const hints = currentLecture.quality?.hints || [];
    if (hints.length > 0) {
      return hints;
    }
    const issues = currentLecture.quality?.issues || [];
    return issues.map((issue) => ({
      issue,
      snippet: null,
      locatable: false
    }));
  }, [currentLecture.quality?.hints, currentLecture.quality?.issues]);
  const reviewHighlightSnippets = useMemo(
    () =>
      reviewHints
        .map((hint) => hint.snippet || '')
        .map((snippet) => snippet.trim())
        .filter((snippet, index, list) => snippet.length > 1 && list.indexOf(snippet) === index),
    [reviewHints]
  );
  const statusUpper = String(currentLecture.status || '').toUpperCase();
  const isQueued = statusUpper === 'QUEUED';
  const isRunning = statusUpper === 'RUNNING';
  const isGenerating = isQueued || isRunning;
  const isDirty = draftContent !== lastSavedContent;
  const hasContent = draftContent.trim().length > 0;
  const generatedContent = currentLecture.markdown || '';
  const hasGeneratedContent = Boolean(generatedContent.trim());
  const generationMeta = currentLecture.generation;
  const lectureOrderLabel = Number.isFinite(lectureOrderNo as number)
    ? String(lectureOrderNo).padStart(2, '0')
    : '-';
  const unifiedUpdatedAt =
    generationMeta?.contentUpdatedAt ||
    generationMeta?.versionCreatedAt ||
    null;
  const readerContent = useMemo(() => stripReaderLeadingTitles(draftContent), [draftContent]);
  const canRestoreGenerated = hasGeneratedContent && draftContent !== generatedContent;
  const generateLabel = isQueued ? '生成排队中...' : isRunning ? '生成中...' : '立即生成';
  const regenerateLabel = isQueued ? '重生成排队中...' : isRunning ? '重生成中...' : '强制重生成';
  const canDecreaseFont = fontScale > FONT_SCALE_MIN + 0.001;
  const canIncreaseFont = fontScale < FONT_SCALE_MAX - 0.001;
  const fontPercent = Math.round(fontScale * 100);

  useEffect(() => {
    if (typeof window === 'undefined') {
      return;
    }
    const raw = window.localStorage.getItem(FONT_SCALE_STORAGE_KEY);
    if (!raw) {
      return;
    }
    const parsed = Number(raw);
    if (!Number.isFinite(parsed)) {
      return;
    }
    const clamped = Math.min(FONT_SCALE_MAX, Math.max(FONT_SCALE_MIN, parsed));
    setFontScale(clamped);
  }, []);

  useEffect(() => {
    if (typeof window === 'undefined') {
      return;
    }
    window.localStorage.setItem(FONT_SCALE_STORAGE_KEY, String(fontScale));
  }, [fontScale]);

  useEffect(() => {
    if (isDirty) {
      return;
    }
    const incoming = currentLecture.markdown || '';
    setDraftContent(incoming);
    setLastSavedContent(incoming);
  }, [currentLecture.markdown, isDirty]);

  const updateSelection = useCallback(() => {
    const textarea = textareaRef.current;
    if (!textarea) {
      setSelectionRange(null);
      setSelectedText('');
      return;
    }

    const start = textarea.selectionStart ?? 0;
    const end = textarea.selectionEnd ?? 0;
    if (start === end) {
      setSelectionRange(null);
      setSelectedText('');
      return;
    }

    setSelectionRange({ start, end });
    setSelectedText(draftContent.slice(start, end));
  }, [draftContent]);

  const applyAiResult = useCallback(
    (result: string) => {
      const trimmed = result.trim();
      if (!trimmed) {
        pushToast({ tone: 'error', title: 'AI 协作返回为空' });
        return;
      }

      if (selectionRange) {
        const patched =
          draftContent.slice(0, selectionRange.start) +
          trimmed +
          draftContent.slice(selectionRange.end);
        setDiffContent(patched);
      } else {
        setDiffContent(`${draftContent}\n\n${trimmed}`.trim());
      }
    },
    [draftContent, pushToast, selectionRange]
  );

  const handleAcceptDiff = useCallback(() => {
    if (!diffContent) return;
    setDraftContent(diffContent);
    setDiffContent(null);
    pushToast({ tone: 'success', title: '已应用 AI 建议' });
  }, [diffContent, pushToast]);

  const handleRejectDiff = useCallback(() => {
    setDiffContent(null);
  }, []);

  const saveDraft = useCallback(async () => {
    if (!draftContent.trim()) {
      pushToast({ tone: 'error', title: '内容为空，无法保存' });
      return;
    }
    setSaving(true);
    try {
      const res = await fetch(`/api/lectures/${lectureId}/save`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ markdown: draftContent })
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.error || data.detail || '保存失败');
      }
      setLastSavedContent(draftContent);
      refetchLecture();
      pushToast({
        tone: 'success',
        title: `保存成功（版本 ${data.versionNo ?? '-'}）`
      });
    } catch (error) {
      const message = error instanceof Error ? error.message : '保存失败';
      pushToast({ tone: 'error', title: '保存失败', description: message });
    } finally {
      setSaving(false);
    }
  }, [draftContent, lectureId, pushToast, refetchLecture]);

  const handleRestoreGenerated = useCallback(() => {
    if (!canRestoreGenerated) {
      return;
    }
    setDraftContent(generatedContent);
    setDiffContent(null);
    setSelectionRange(null);
    setSelectedText('');
    pushToast({ tone: 'success', title: '已恢复到生成稿' });
  }, [canRestoreGenerated, generatedContent, pushToast]);

  const downloadLecture = useCallback(
    async (format: 'pdf' | 'md') => {
      setDownloadingFormat(format);
      try {
        const response = await fetch(`/api/lectures/${lectureId}/download?format=${format}`);
        if (!response.ok) {
          let message = '下载失败';
          try {
            const data = (await response.json()) as { error?: string; detail?: string };
            message = data.error || data.detail || message;
          } catch {
            message = await response.text();
          }
          throw new Error(message);
        }

        const blob = await response.blob();
        const disposition = response.headers.get('content-disposition') || '';
        const utf8NameMatch = disposition.match(/filename\*=UTF-8''([^;]+)/i);
        const plainNameMatch = disposition.match(/filename="?([^\";]+)"?/i);
        const fileName = decodeURIComponent(
          utf8NameMatch?.[1] || plainNameMatch?.[1] || `lecture-${lectureId}.${format}`
        );

        const url = URL.createObjectURL(blob);
        const anchor = document.createElement('a');
        anchor.href = url;
        anchor.download = fileName;
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
        URL.revokeObjectURL(url);

        pushToast({
          tone: 'success',
          title: `已下载小节 ${format.toUpperCase()}`
        });
      } catch (error) {
        const message = error instanceof Error ? error.message : '下载失败';
        pushToast({ tone: 'error', title: '导出失败', description: message });
      } finally {
        setDownloadingFormat(null);
      }
    },
    [lectureId, pushToast]
  );

  const locateReviewSnippet = useCallback(
    (snippet: string | null) => {
      const targetSnippet = String(snippet || '').trim();
      if (!targetSnippet) {
        pushToast({
          tone: 'error',
          title: '该问题是规则缺失类',
          description: '当前没有可直接定位的文本，请在编辑模式按问题说明修正。'
        });
        return;
      }

      if (mode !== 'read') {
        setMode('read');
      }

      window.setTimeout(() => {
        const key = encodeURIComponent(targetSnippet.toLowerCase());
        const target = document.querySelector(
          `.reader-markdown mark.md-review-mark[data-review-key="${key}"]`
        ) as HTMLElement | null;
        if (!target) {
          pushToast({
            tone: 'error',
            title: '未定位到文本',
            description: '可能内容已修改，请保存后再试。'
          });
          return;
        }

        target.scrollIntoView({ behavior: 'smooth', block: 'center' });
        target.classList.add('is-focus');
        window.setTimeout(() => target.classList.remove('is-focus'), 1600);
      }, mode === 'read' ? 0 : 40);
    },
    [mode, pushToast]
  );

  const adjustFontScale = useCallback((direction: -1 | 1) => {
    setFontScale((prev) => {
      const next = prev + direction * FONT_SCALE_STEP;
      const clamped = Math.min(FONT_SCALE_MAX, Math.max(FONT_SCALE_MIN, next));
      return Number(clamped.toFixed(2));
    });
  }, []);

  const resetFontScale = useCallback(() => {
    setFontScale(1);
  }, []);

  return (
    <section className="reader-layout">
      <aside className="reader-aside">
        <h3>章节状态</h3>
        <dl>
          <div>
            <dt>缓存来源</dt>
            <dd>{currentLecture.fromCache ? '是' : '否'}</dd>
          </div>
          <div>
            <dt>当前小节</dt>
            <dd>{lectureOrderLabel}</dd>
          </div>
          <div>
            <dt>生成状态</dt>
            <dd>
              <StatusChip status={currentLecture.status} />
            </dd>
          </div>
          <div>
            <dt>质量分</dt>
            <dd>{currentLecture.quality?.score ?? '-'}</dd>
          </div>
          <div>
            <dt>估算成本</dt>
            <dd>${currentLecture.cost?.estimatedUsd ?? 0}</dd>
          </div>
          <div>
            <dt>当前版本</dt>
            <dd>{generationMeta?.versionNo ?? '-'}</dd>
          </div>
          <div>
            <dt>更新时间</dt>
            <dd>{formatDateTime(unifiedUpdatedAt)}</dd>
          </div>
        </dl>

        <div className="reader-actions" style={{ marginTop: 16 }}>
          <button
            type="button"
            className="cta-btn"
            onClick={saveDraft}
            disabled={saving || !hasContent || !isDirty}
          >
            {saving ? '保存中...' : !hasContent ? '无可保存内容' : isDirty ? '保存编辑' : '已保存'}
          </button>
          {!hasGeneratedContent ? (
            <JobActionButton
              label={generateLabel}
              path={`/api/lectures/${lectureId}/generate`}
              disabled={isGenerating}
              onSuccess={() => {
                void refetchLecture();
              }}
            />
          ) : null}
          <button
            type="button"
            className="ghost-btn"
            onClick={handleRestoreGenerated}
            disabled={saving || !canRestoreGenerated}
          >
            {canRestoreGenerated ? '恢复到生成稿' : '已是生成稿'}
          </button>
          {hasGeneratedContent ? (
            <JobActionButton
              label={regenerateLabel}
              path={`/api/lectures/${lectureId}/regenerate`}
              disabled={isGenerating}
              onSuccess={() => {
                void refetchLecture();
              }}
            />
          ) : null}
          <button
            type="button"
            className="ghost-btn"
            onClick={() => void downloadLecture('pdf')}
            disabled={downloadingFormat !== null || isGenerating || !hasGeneratedContent}
          >
            {downloadingFormat === 'pdf' ? '下载 PDF 中...' : '下载本小节 PDF'}
          </button>
          <button
            type="button"
            className="ghost-btn"
            onClick={() => void downloadLecture('md')}
            disabled={downloadingFormat !== null || isGenerating || !hasGeneratedContent}
          >
            {downloadingFormat === 'md' ? '下载 MD 中...' : '下载本小节 MD'}
          </button>
        </div>

        {mode === 'ai' && selectedText && (
          <div style={{ marginTop: 16 }}>
            <AiSidecar
              selectedText={selectedText}
              lectureId={lectureId}
              onResult={applyAiResult}
            />
          </div>
        )}
      </aside>

      <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div className="reader-toolbar-row">
          <div className="reader-toolbar-left">
            <ReaderModeSwitcher mode={mode} onChange={setMode} />
            <div className="reader-font-controls" aria-label="Markdown 字号调整">
              <button
                type="button"
                className="ghost-btn"
                onClick={() => adjustFontScale(-1)}
                disabled={!canDecreaseFont}
                aria-label="减小字号"
                title="减小字号"
              >
                A-
              </button>
              <button
                type="button"
                className="ghost-btn"
                onClick={resetFontScale}
                aria-label="恢复默认字号"
                disabled={Math.abs(fontScale - 0.9) < 0.001}
                title="恢复默认字号"
              >
                {fontPercent}%
              </button>
              <button
                type="button"
                className="ghost-btn"
                onClick={() => adjustFontScale(1)}
                disabled={!canIncreaseFont}
                aria-label="增大字号"
                title="增大字号"
              >
                A+
              </button>
            </div>
          </div>
          {needsReview ? (
            <span
              style={{
                fontSize: 12,
                fontWeight: 600,
                color: 'var(--status-review)',
                background: 'var(--status-review-bg)',
                padding: '4px 10px',
                borderRadius: 'var(--radius-full)'
              }}
            >
              需要人工审查
            </span>
          ) : null}
        </div>

        {needsReview && reviewHints.length > 0 ? (
          <section className="reader-review-panel" aria-label="待复核问题列表">
            <header className="reader-review-header">
              <h4>待复核清单</h4>
              <span>{reviewHints.length} 项</span>
            </header>
            <div className="reader-review-list">
              {reviewHints.map((hint, index) => (
                <article key={`${hint.issue}-${index}`} className="reader-review-item">
                  <p className="reader-review-issue">{index + 1}. {hint.issue}</p>
                  {hint.snippet ? (
                    <p className="reader-review-snippet">{hint.snippet}</p>
                  ) : (
                    <p className="reader-review-empty">该项为规则缺失类问题，请按提示手动补全内容。</p>
                  )}
                  <div className="reader-review-actions">
                    <button
                      type="button"
                      className="ghost-btn"
                      onClick={() => locateReviewSnippet(hint.snippet)}
                      disabled={!hint.locatable}
                    >
                      定位到正文
                    </button>
                  </div>
                </article>
              ))}
            </div>
          </section>
        ) : null}

        {diffContent ? (
          <DiffViewerPanel
            oldContent={draftContent}
            newContent={diffContent}
            onAcceptAll={handleAcceptDiff}
            onReject={handleRejectDiff}
          />
        ) : mode === 'read' ? (
          <div className="reader-content">
            {readerContent ? (
              <MarkdownViewer
                content={readerContent}
                highlights={reviewHighlightSnippets}
                fontScale={fontScale}
              />
            ) : (
              <p className="empty">
                {isGenerating
                  ? isQueued
                    ? '章节生成任务排队中，请稍候自动刷新...'
                    : '章节生成任务进行中，请稍候自动刷新...'
                  : '暂无缓存内容，请触发生成。'}
              </p>
            )}
          </div>
        ) : (
          <div className="reader-content">
            <textarea
              ref={textareaRef}
              className="reader-textarea"
              value={draftContent}
              onChange={(event) => setDraftContent(event.target.value)}
              onSelect={updateSelection}
              onKeyUp={updateSelection}
              onMouseUp={updateSelection}
              placeholder="在这里编辑章节内容。AI 协作模式下，请先选择文本再触发动作。"
            />
          </div>
        )}
      </div>
    </section>
  );
}
