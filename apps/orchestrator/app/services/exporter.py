from __future__ import annotations

from pathlib import Path
import re
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import Paragraph, Preformatted, SimpleDocTemplate, Spacer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.content_postprocess import strip_book_navigation
from app.models import Course, ExportJob, JobStatus, Lecture

EXPORT_DIR = Path('/tmp/exports')
_FONT_NAME = 'STSong-Light'
_FALLBACK_FONT = 'Helvetica'


def _ensure_cjk_font() -> str:
    try:
        pdfmetrics.getFont(_FONT_NAME)
        return _FONT_NAME
    except KeyError:
        try:
            pdfmetrics.registerFont(UnicodeCIDFont(_FONT_NAME))
            return _FONT_NAME
        except Exception:
            return _FALLBACK_FONT


def _sanitize_text(value: str) -> str:
    text = str(value or '').replace('\t', '    ').replace('\x00', '')
    text = re.sub(r'[\x01-\x08\x0b\x0c\x0e-\x1f\x7f]', '', text)
    return text


def _normalize_markdown_for_export(markdown: str | None) -> str:
    cleaned = strip_book_navigation(markdown or '').strip()
    return cleaned or '暂无生成内容'


def _slug(value: str) -> str:
    base = re.sub(r'\s+', '-', (value or '').strip().lower())
    base = re.sub(r'[^a-z0-9\-_]+', '-', base).strip('-')
    return base or 'lecture'


def _is_cjk(ch: str) -> bool:
    code = ord(ch)
    return (
        0x4E00 <= code <= 0x9FFF or
        0x3400 <= code <= 0x4DBF or
        0x3040 <= code <= 0x30FF or
        0xAC00 <= code <= 0xD7A3
    )


def _join_soft_lines(lines: list[str]) -> str:
    parts = [line.strip() for line in lines if line.strip()]
    if not parts:
        return ''
    joined = parts[0]
    for current in parts[1:]:
        prev = joined[-1]
        sep = '' if _is_cjk(prev) and _is_cjk(current[0]) else ' '
        joined = f'{joined}{sep}{current}'
    return joined


def _inline_markdown_to_paragraph(text: str) -> str:
    rendered = escape(_sanitize_text(text))
    rendered = re.sub(r'\[([^\]]+)\]\(([^)]+)\)', r'\1 (\2)', rendered)
    rendered = re.sub(r'`([^`\n]+)`', r'<font face="Courier">\1</font>', rendered)
    rendered = re.sub(r'\*\*([^*\n]+)\*\*', r'<b>\1</b>', rendered)
    rendered = re.sub(r'__([^_\n]+)__', r'<b>\1</b>', rendered)
    rendered = re.sub(r'(?<!\*)\*([^*\n]+)\*(?!\*)', r'<i>\1</i>', rendered)
    rendered = re.sub(r'(?<!_)_([^_\n]+)_(?!_)', r'<i>\1</i>', rendered)
    return rendered


def _build_styles(font_name: str) -> dict[str, ParagraphStyle]:
    sample = getSampleStyleSheet()
    return {
        'title': ParagraphStyle(
            'ExportTitle',
            parent=sample['Title'],
            fontName=font_name,
            fontSize=20,
            leading=28,
            textColor=colors.HexColor('#0f172a'),
            spaceAfter=10
        ),
        'h2': ParagraphStyle(
            'ExportH2',
            parent=sample['Heading2'],
            fontName=font_name,
            fontSize=16,
            leading=22,
            textColor=colors.HexColor('#111827'),
            spaceBefore=8,
            spaceAfter=6
        ),
        'h3': ParagraphStyle(
            'ExportH3',
            parent=sample['Heading3'],
            fontName=font_name,
            fontSize=13,
            leading=19,
            textColor=colors.HexColor('#1f2937'),
            spaceBefore=6,
            spaceAfter=4
        ),
        'body': ParagraphStyle(
            'ExportBody',
            parent=sample['BodyText'],
            fontName=font_name,
            fontSize=11.5,
            leading=19,
            textColor=colors.HexColor('#1f2937'),
            spaceAfter=4,
            wordWrap='CJK'
        ),
        'bullet': ParagraphStyle(
            'ExportBullet',
            parent=sample['BodyText'],
            fontName=font_name,
            fontSize=11.5,
            leading=19,
            leftIndent=14,
            firstLineIndent=-8,
            textColor=colors.HexColor('#1f2937'),
            wordWrap='CJK'
        ),
        'code': ParagraphStyle(
            'ExportCode',
            parent=sample['Code'],
            fontName=font_name,
            fontSize=10.5,
            leading=15,
            backColor=colors.HexColor('#f3f4f6'),
            borderColor=colors.HexColor('#d1d5db'),
            borderWidth=0.6,
            borderPadding=6,
            wordWrap='CJK'
        )
    }


def _render_markdown_story(title: str, markdown: str, font_name: str) -> list:
    styles = _build_styles(font_name)
    story: list = [Paragraph(_inline_markdown_to_paragraph(title), styles['title']), Spacer(1, 4)]
    lines = _sanitize_text(markdown).splitlines()

    paragraph_lines: list[str] = []
    list_items: list[str] = []
    code_lines: list[str] = []
    in_code_block = False

    def flush_paragraph() -> None:
        nonlocal paragraph_lines
        text = _join_soft_lines(paragraph_lines)
        if text:
            story.append(Paragraph(_inline_markdown_to_paragraph(text), styles['body']))
        paragraph_lines = []

    def flush_list() -> None:
        nonlocal list_items
        for item in list_items:
            story.append(Paragraph(f'• {_inline_markdown_to_paragraph(item)}', styles['bullet']))
        list_items = []

    def flush_code() -> None:
        nonlocal code_lines
        if code_lines:
            text = '\n'.join(code_lines).rstrip() or ' '
            story.append(Preformatted(text, styles['code']))
            story.append(Spacer(1, 4))
        code_lines = []

    for raw in lines:
        stripped = raw.strip()

        if stripped.startswith('```'):
            flush_paragraph()
            flush_list()
            if in_code_block:
                flush_code()
                in_code_block = False
            else:
                in_code_block = True
            continue

        if in_code_block:
            code_lines.append(raw.rstrip('\n'))
            continue

        if not stripped:
            flush_paragraph()
            flush_list()
            continue

        heading = re.match(r'^(#{1,6})\s+(.+)$', stripped)
        if heading:
            flush_paragraph()
            flush_list()
            level = len(heading.group(1))
            heading_text = _inline_markdown_to_paragraph(heading.group(2).strip())
            style_key = 'h2' if level <= 2 else 'h3'
            story.append(Paragraph(heading_text, styles[style_key]))
            continue

        list_match = re.match(r'^\s*[-*]\s+(.+)$', raw)
        if list_match:
            flush_paragraph()
            list_items.append(list_match.group(1).strip())
            continue

        flush_list()
        paragraph_lines.append(raw.rstrip())

    flush_paragraph()
    flush_list()
    flush_code()
    return story


def _write_pdf(title: str, markdown: str, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    font_name = _ensure_cjk_font()
    document = SimpleDocTemplate(
        str(output_path),
        pagesize=A4,
        leftMargin=18 * mm,
        rightMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=16 * mm,
        title=title
    )
    story = _render_markdown_story(title, markdown, font_name)
    document.build(story)


def export_lecture_file(lecture: Lecture, export_format: str = 'pdf') -> Path:
    content = _normalize_markdown_for_export(lecture.generated_content)
    ext = (export_format or 'pdf').lower()
    filename = f'lecture-{_slug(lecture.title)}-{lecture.id}.{ext}'
    output = EXPORT_DIR / filename
    output.parent.mkdir(parents=True, exist_ok=True)

    if ext == 'md':
        output.write_text(content, encoding='utf-8')
        return output

    _write_pdf(lecture.title, content, output)
    return output


def export_course_file(course: Course, lectures: list[Lecture], export_format: str = 'pdf') -> Path:
    ext = (export_format or 'pdf').lower()
    markdown_chunks: list[str] = []
    for lecture in lectures:
        markdown_chunks.append(f'### {lecture.title}')
        markdown_chunks.append(_normalize_markdown_for_export(lecture.generated_content))
        markdown_chunks.append('')
    content = '\n'.join(markdown_chunks).strip() or '暂无生成内容'

    filename = f'course-{_slug(course.name)}-{course.id}.{ext}'
    output = EXPORT_DIR / filename
    output.parent.mkdir(parents=True, exist_ok=True)

    if ext == 'md':
        output.write_text(content, encoding='utf-8')
        return output

    _write_pdf(course.name, content, output)
    return output


def run_export_job(session: Session, export_job_id: str) -> JobStatus:
    export_job = session.scalar(select(ExportJob).where(ExportJob.id == export_job_id))
    if export_job is None:
        return JobStatus.FAILED

    export_job.status = JobStatus.RUNNING

    if export_job.lecture_id:
        lecture = session.scalar(select(Lecture).where(Lecture.id == export_job.lecture_id))
        if lecture is None:
            export_job.status = JobStatus.FAILED
            export_job.message = 'Lecture not found'
            return JobStatus.FAILED

        output = export_lecture_file(lecture, export_job.export_format)
        export_job.output_path = str(output)
        export_job.status = JobStatus.PASSED
        export_job.message = f'Lecture export completed ({export_job.export_format})'
        return JobStatus.PASSED

    if export_job.course_id:
        course = session.scalar(select(Course).where(Course.id == export_job.course_id))
        if course is None:
            export_job.status = JobStatus.FAILED
            export_job.message = 'Course not found'
            return JobStatus.FAILED

        lectures = session.scalars(
            select(Lecture).where(Lecture.course_id == course.id).order_by(Lecture.order_no)
        ).all()

        output = export_course_file(course, lectures, export_job.export_format)
        export_job.output_path = str(output)
        export_job.status = JobStatus.PASSED
        export_job.message = f'Course export completed ({export_job.export_format})'
        return JobStatus.PASSED

    export_job.status = JobStatus.FAILED
    export_job.message = 'Either lecture_id or course_id is required'
    return JobStatus.FAILED
