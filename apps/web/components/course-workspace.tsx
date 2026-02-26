'use client';

import Link from 'next/link';
import { useEffect, useMemo, useState } from 'react';
import { JobActionButton } from '@/components/job-action-button';
import { MarkdownViewer } from '@/components/markdown-viewer';
import { StatusChip } from '@/components/status-chip';
import { useToast } from '@/components/toast-provider';
import { useAuth } from '@/lib/auth';
import { CourseDetail, SectionNode } from '@/lib/types';

const EDIT_ROLES = new Set(['owner', 'admin', 'editor']);
const READONLY_STATUSES = new Set(['PUBLISHED']);
const READER_FONT_SCALE_STORAGE_KEY = 'mlbook.reader.markdown-font-scale';
const READER_FONT_SCALE_MIN = 0.85;
const READER_FONT_SCALE_MAX = 1.35;
const READER_FONT_SCALE_DEFAULT = 0.9;

type EditableLecture = {
  id: string;
  title: string;
  titleZh?: string | null;
  orderNo: number;
  status: string;
  hasCache: boolean;
};

type EditableSection = {
  id: string;
  title: string;
  titleZh?: string | null;
  orderNo: number;
  lectures: EditableLecture[];
};

function cloneSections(sections: SectionNode[]): EditableSection[] {
  return sections.map((section) => ({
    id: section.id,
    title: section.title,
    titleZh: section.titleZh || section.title,
    orderNo: section.orderNo,
    lectures: section.lectures.map((lecture) => ({
      id: lecture.id,
      title: lecture.title,
      titleZh: lecture.titleZh || lecture.title,
      orderNo: lecture.orderNo,
      status: lecture.status,
      hasCache: lecture.hasCache
    }))
  }));
}

export function CourseWorkspace({ initialCourse }: { initialCourse: CourseDetail }) {
  const { user } = useAuth();
  const { pushToast } = useToast();
  const [course, setCourse] = useState<CourseDetail>(initialCourse);
  const [isOverviewEditing, setIsOverviewEditing] = useState(false);
  const [overviewDraft, setOverviewDraft] = useState(
    initialCourse.overviewMarkdownZh || initialCourse.overviewMarkdown || ''
  );
  const [isOverviewSaving, setIsOverviewSaving] = useState(false);
  const [isOutlineEditing, setIsOutlineEditing] = useState(false);
  const [outlineDraft, setOutlineDraft] = useState<EditableSection[]>(cloneSections(initialCourse.sections));
  const [isOutlineSaving, setIsOutlineSaving] = useState(false);
  const [isRegeneratingOverview, setIsRegeneratingOverview] = useState(false);
  const [isRegeneratingOutline, setIsRegeneratingOutline] = useState(false);
  const [overviewFontScale, setOverviewFontScale] = useState(READER_FONT_SCALE_DEFAULT);

  const role = user?.role?.toLowerCase() || 'owner';
  const canEditByRole = EDIT_ROLES.has(role);
  const isPublished = READONLY_STATUSES.has((course.status || '').toUpperCase());
  const isReadOnly = !canEditByRole || isPublished;
  const sectionCount = course.sections.length;
  const lectureCount = course.sections.reduce((sum, section) => sum + section.lectures.length, 0);
  const overviewForDisplay = course.overviewMarkdownZh || course.overviewMarkdown || '';

  useEffect(() => {
    if (typeof window === 'undefined') {
      return;
    }
    const raw = window.localStorage.getItem(READER_FONT_SCALE_STORAGE_KEY);
    if (!raw) {
      return;
    }
    const parsed = Number(raw);
    if (!Number.isFinite(parsed)) {
      return;
    }
    const clamped = Math.min(READER_FONT_SCALE_MAX, Math.max(READER_FONT_SCALE_MIN, parsed));
    setOverviewFontScale(clamped);
  }, []);

  const readOnlyReason = useMemo(() => {
    if (isPublished) {
      return '课程已发布，当前仅支持阅读。';
    }
    if (!canEditByRole) {
      return '当前账号为只读角色，无编辑权限。';
    }
    return '';
  }, [canEditByRole, isPublished]);

  async function saveOverview() {
    const content = overviewDraft.trim();
    if (!content) {
      pushToast({ tone: 'error', title: '保存失败', description: '课程简介不能为空。' });
      return;
    }
    setIsOverviewSaving(true);
    try {
      const res = await fetch(`/api/courses/${course.id}/overview`, {
        method: 'PUT',
        headers: {
          'Content-Type': 'application/json',
          'x-user-role': role
        },
        body: JSON.stringify({ overviewMarkdownZh: content })
      });
      const data = (await res.json().catch(() => ({}))) as { error?: string };
      if (!res.ok) {
        pushToast({ tone: 'error', title: '保存失败', description: data.error || '课程简介更新失败' });
        return;
      }
      setCourse((prev) => ({ ...prev, overviewMarkdownZh: content }));
      setIsOverviewEditing(false);
      pushToast({ tone: 'success', title: '课程简介已保存' });
    } catch {
      pushToast({ tone: 'error', title: '保存失败', description: '网络异常，请稍后再试。' });
    } finally {
      setIsOverviewSaving(false);
    }
  }

  function updateSectionTitle(sectionId: string, value: string) {
    setOutlineDraft((prev) =>
      prev.map((section) => (section.id === sectionId ? { ...section, titleZh: value } : section))
    );
  }

  function updateLectureTitle(sectionId: string, lectureId: string, value: string) {
    setOutlineDraft((prev) =>
      prev.map((section) =>
        section.id === sectionId
          ? {
            ...section,
            lectures: section.lectures.map((lecture) =>
              lecture.id === lectureId ? { ...lecture, titleZh: value } : lecture
            )
          }
          : section
      )
    );
  }

  async function saveOutline() {
    setIsOutlineSaving(true);
    const payload = {
      sections: outlineDraft.map((section) => ({
        id: section.id,
        titleZh: (section.titleZh || section.title).trim(),
        lectures: section.lectures.map((lecture) => ({
          id: lecture.id,
          titleZh: (lecture.titleZh || lecture.title).trim()
        }))
      }))
    };
    try {
      const res = await fetch(`/api/courses/${course.id}/outline`, {
        method: 'PUT',
        headers: {
          'Content-Type': 'application/json',
          'x-user-role': role
        },
        body: JSON.stringify(payload)
      });
      const data = (await res.json().catch(() => ({}))) as { error?: string };
      if (!res.ok) {
        pushToast({ tone: 'error', title: '保存失败', description: data.error || '课程大纲更新失败' });
        return;
      }

      const nextSections = outlineDraft.map((section) => ({
        ...section,
        titleZh: (section.titleZh || section.title).trim(),
        lectures: section.lectures.map((lecture) => ({
          ...lecture,
          titleZh: (lecture.titleZh || lecture.title).trim()
        }))
      }));
      setCourse((prev) => ({
        ...prev,
        sections: nextSections
      }));
      setOutlineDraft(nextSections);
      setIsOutlineEditing(false);
      pushToast({ tone: 'success', title: '课程大纲已保存' });
    } catch {
      pushToast({ tone: 'error', title: '保存失败', description: '网络异常，请稍后再试。' });
    } finally {
      setIsOutlineSaving(false);
    }
  }

  function cancelOutlineEdit() {
    setOutlineDraft(cloneSections(course.sections));
    setIsOutlineEditing(false);
  }

  function cancelOverviewEdit() {
    setOverviewDraft(course.overviewMarkdownZh || course.overviewMarkdown || '');
    setIsOverviewEditing(false);
  }

  async function refreshCourseDetail() {
    const res = await fetch(`/api/courses/${course.id}`, { cache: 'no-store' });
    if (!res.ok) {
      throw new Error('课程刷新失败');
    }
    const next = (await res.json()) as CourseDetail;
    setCourse(next);
    setOverviewDraft(next.overviewMarkdownZh || next.overviewMarkdown || '');
    setOutlineDraft(cloneSections(next.sections));
  }

  async function regenerateOverview() {
    setIsRegeneratingOverview(true);
    try {
      const res = await fetch(`/api/courses/${course.id}/overview/regenerate`, { method: 'POST' });
      const data = (await res.json().catch(() => ({}))) as { error?: string };
      if (!res.ok) {
        throw new Error(data.error || '课程简介重生成失败');
      }
      await refreshCourseDetail();
      pushToast({ tone: 'success', title: '课程简介已重新生成' });
    } catch (error) {
      pushToast({
        tone: 'error',
        title: '重生成失败',
        description: error instanceof Error ? error.message : '课程简介重生成失败'
      });
    } finally {
      setIsRegeneratingOverview(false);
    }
  }

  async function regenerateOutline() {
    setIsRegeneratingOutline(true);
    try {
      const res = await fetch(`/api/courses/${course.id}/outline/regenerate`, { method: 'POST' });
      const data = (await res.json().catch(() => ({}))) as { error?: string };
      if (!res.ok) {
        throw new Error(data.error || '课程大纲重生成失败');
      }
      await refreshCourseDetail();
      pushToast({ tone: 'success', title: '课程大纲已重新生成' });
    } catch (error) {
      pushToast({
        tone: 'error',
        title: '重生成失败',
        description: error instanceof Error ? error.message : '课程大纲重生成失败'
      });
    } finally {
      setIsRegeneratingOutline(false);
    }
  }

  return (
    <section className="surface">
      <div className="headline-row course-headline">
        <div className="course-headline-main">
          <p className="kicker">课程工作台</p>
          <h2 className="course-title">{course.name}</h2>
          <div className="course-meta-lines">
            <p className="muted">分类：{course.categoryName}</p>
            <p className="muted">状态：{course.status}</p>
            <p className="muted">
              目录来源：{course.outlineSource === 'markdown' ? '课程 Markdown' : 'captions 回退'}
            </p>
          </div>
          <p className="muted course-path" title={course.fullScriptPath || ''}>
            脚本路径：{course.fullScriptPath || '未找到 .md 文件'}
          </p>
          {isReadOnly ? (
            <p className="muted" style={{ marginTop: 8, color: '#b45309' }}>
              {readOnlyReason}
            </p>
          ) : null}
        </div>
        <div className="inline-actions course-headline-actions">
          <JobActionButton label="批量预生成" path={`/api/courses/${course.id}/generate-batch`} />
          <JobActionButton
            label="刷新目录"
            path="/api/scan"
            onSuccess={() => {
              void refreshCourseDetail();
            }}
          />
        </div>
      </div>

      <article className="course-summary-card" style={{ marginBottom: 12 }}>
        <header>
          <h3>课程简介</h3>
          <div className="inline-actions">
            <span className={`outline-source-chip ${course.outlineSource === 'markdown' ? 'md' : 'fallback'}`}>
              {course.outlineSource === 'markdown' ? '来源：课程 .md' : '来源：captions 回退'}
            </span>
            {!isReadOnly && !isOverviewEditing ? (
              <>
                <button
                  type="button"
                  className="ghost-btn"
                  onClick={regenerateOverview}
                  disabled={isRegeneratingOverview || isRegeneratingOutline}
                >
                  {isRegeneratingOverview ? '重生成中...' : '重新生成简介'}
                </button>
                <button type="button" className="ghost-btn" onClick={() => setIsOverviewEditing(true)}>
                  编辑简介
                </button>
              </>
            ) : null}
          </div>
        </header>

        {isOverviewEditing ? (
          <div style={{ display: 'grid', gap: 10 }}>
            <textarea
              className="reader-textarea"
              style={{ minHeight: 220 }}
              value={overviewDraft}
              onChange={(event) => setOverviewDraft(event.target.value)}
            />
            <div className="inline-actions">
              <button type="button" className="cta-btn" onClick={saveOverview} disabled={isOverviewSaving}>
                {isOverviewSaving ? '保存中...' : '保存简介'}
              </button>
              <button type="button" className="ghost-btn" onClick={cancelOverviewEdit} disabled={isOverviewSaving}>
                取消
              </button>
            </div>
          </div>
        ) : overviewForDisplay ? (
          <div className="course-overview-markdown">
            <MarkdownViewer content={overviewForDisplay} ariaLabel="课程简介" fontScale={overviewFontScale} />
          </div>
        ) : (
          <p className="muted" style={{ margin: 0 }}>
            当前课程未提取到简介内容，请检查课程同名 `.md` 文件结构。
          </p>
        )}

        <footer>
          <span>{sectionCount} 个大章节</span>
          <span>{lectureCount} 个小章节</span>
        </footer>
      </article>

      <div className="chapter-tree tree-accordion">
        <div className="inline-actions" style={{ justifyContent: 'space-between', marginBottom: 8 }}>
          <h3 style={{ margin: 0, fontSize: 'var(--text-md)' }}>课程大纲</h3>
          {!isReadOnly ? (
            <div className="inline-actions">
              {!isOutlineEditing ? (
                <>
                  <button
                    type="button"
                    className="ghost-btn"
                    onClick={regenerateOutline}
                    disabled={isRegeneratingOutline || isRegeneratingOverview}
                  >
                    {isRegeneratingOutline ? '重生成中...' : '重新生成大纲'}
                  </button>
                  <button type="button" className="ghost-btn" onClick={() => setIsOutlineEditing(true)}>
                    编辑大纲
                  </button>
                </>
              ) : (
                <>
                  <button type="button" className="cta-btn" onClick={saveOutline} disabled={isOutlineSaving}>
                    {isOutlineSaving ? '保存中...' : '保存大纲'}
                  </button>
                  <button type="button" className="ghost-btn" onClick={cancelOutlineEdit} disabled={isOutlineSaving}>
                    取消
                  </button>
                </>
              )}
            </div>
          ) : null}
        </div>

        {outlineDraft.map((section) => (
          <details key={section.id} className="chapter-card section-accordion" open>
            <summary>
              {isOutlineEditing && !isReadOnly ? (
                <input
                  value={section.titleZh || ''}
                  onChange={(event) => updateSectionTitle(section.id, event.target.value)}
                  onClick={(event) => event.stopPropagation()}
                  className="reader-textarea"
                  style={{ minHeight: 0, height: 42, padding: '10px 12px' }}
                />
              ) : (
                <h3>{section.titleZh || section.title}</h3>
              )}
              <span>{section.lectures.length} 小节</span>
            </summary>
            <ul>
              {section.lectures.map((lecture) => (
                <li key={lecture.id}>
                  {isOutlineEditing && !isReadOnly ? (
                    <div style={{ display: 'grid', gap: 8, width: '100%' }}>
                      <input
                        value={lecture.titleZh || ''}
                        onChange={(event) => updateLectureTitle(section.id, lecture.id, event.target.value)}
                        className="reader-textarea"
                        style={{ minHeight: 0, height: 40, padding: '8px 10px' }}
                      />
                      <small className="muted">小节 {String(lecture.orderNo).padStart(2, '0')}</small>
                    </div>
                  ) : (
                    <Link href={`/reader/${lecture.id}`}>
                      <div>
                        <p>{lecture.titleZh || lecture.title}</p>
                        <small>小节 {String(lecture.orderNo).padStart(2, '0')}</small>
                      </div>
                      <div className="inline-actions">
                        {lecture.hasCache ? <span className="cache-hit">缓存命中</span> : null}
                        <StatusChip status={lecture.status} />
                      </div>
                    </Link>
                  )}
                </li>
              ))}
            </ul>
          </details>
        ))}
      </div>
    </section>
  );
}
