from __future__ import annotations

from collections import defaultdict
from datetime import datetime
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.llm_client import complete_cached
from app.models import Category, Course, Lecture, Section
from app.queue import redis_client
from app.rbac import Tenant


@dataclass
class LectureSpec:
    order_no: int
    title: str
    title_zh: str | None
    source_script_path: str | None
    raw_excerpt: str | None


@dataclass
class SectionSpec:
    order_no: int
    title: str
    title_zh: str | None
    source_script_path: str | None
    lectures: list[LectureSpec]


@dataclass
class MarkdownParseResult:
    sections: list[SectionSpec]
    overview_markdown: str | None


def _normalize_name(value: str) -> str:
    return re.sub(r'[^\w\u4e00-\u9fff]+', '', value.lower())


def _extract_numeric_prefix(file_name: str) -> int:
    match = re.search(r'(\d+)', file_name)
    if match:
        return int(match.group(1))
    return 999999


def _score_markdown_candidate(file: Path, course_dir: Path) -> tuple[float, int, int]:
    """Rank markdown candidates by content quality, not filename similarity."""
    try:
        sample = file.read_text(encoding='utf-8', errors='ignore')[:50000]
    except OSError:
        sample = ''

    normalized = _normalize_heading_text(sample)
    content_score = 0.0
    if '课程描述' in normalized:
        content_score += 6.0
    if '目录' in normalized:
        content_score += 6.0
    if '完整字幕内容' in normalized:
        content_score += 8.0
    elif '完整字幕' in normalized:
        content_score += 6.5
    if '###' in sample and re.search(r'^\s*[-*]\s+', sample, flags=re.MULTILINE):
        content_score += 3.0
    if re.search(r'^\s*#{2,3}\s+', sample, flags=re.MULTILINE):
        content_score += 1.0

    # Prefer larger files only as a tie-breaker for likely "full transcript" files.
    file_size = file.stat().st_size
    depth = len(file.relative_to(course_dir).parts)
    return content_score, file_size, -depth


def _pick_best_script(course_dir: Path, course_name: str) -> Path | None:
    _ = course_name
    md_files = [p for p in course_dir.rglob('*.md') if p.is_file()]
    if not md_files:
        return None

    scored = [(*_score_markdown_candidate(file, course_dir), file) for file in md_files]
    scored.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
    return scored[0][3]


def _read_excerpt(path: Path, limit: int = 1800) -> str:
    try:
        return path.read_text(encoding='utf-8', errors='ignore')[:limit]
    except FileNotFoundError:
        return ''


def _extract_headings(text: str) -> list[tuple[int, str, int]]:
    headings: list[tuple[int, str, int]] = []
    for line_number, raw in enumerate(text.splitlines()):
        match = re.match(r'^\s{0,3}(#{1,6})\s+(.+?)\s*$', raw)
        if not match:
            continue
        level = len(match.group(1))
        title = re.sub(r'\s+#+\s*$', '', match.group(2)).strip()
        if title:
            headings.append((level, title, line_number))
    return headings


def _normalize_heading_text(title: str) -> str:
    return re.sub(r'[^\w\u4e00-\u9fff]+', '', title.lower())


def _find_heading_line(
    headings: list[tuple[int, str, int]],
    token: str,
    *,
    level: int | None = None,
    after_line: int | None = None
) -> int | None:
    for heading_level, heading_title, line_no in headings:
        if level is not None and heading_level != level:
            continue
        if after_line is not None and line_no <= after_line:
            continue
        if token in _normalize_heading_text(heading_title):
            return line_no
    return None


def _clean_outline_lecture_title(raw_title: str) -> str:
    title = raw_title.strip()
    title = re.sub(r'^\[[xX ]\]\s*', '', title)
    title = re.sub(r'^#{1,6}\s*', '', title)
    title = re.sub(r'\[(.*?)\]\((.*?)\)', r'\1', title)
    title = re.sub(r'[*_`]+', '', title)
    title = re.sub(r'^\d+\s*([.)、:：\-])?\s*', '', title)
    title = re.sub(r'\s+', ' ', title)
    return title.strip(' -\t')[:220]


def _extract_outline_lecture_order(raw_title: str) -> int | None:
    line = raw_title.strip()
    match = re.match(r'^(\d{1,5})(?:\s*[.)、:：\-])?(?:\s+|$)', line)
    if not match:
        return None
    try:
        return int(match.group(1))
    except ValueError:
        return None


def _extract_overview_by_markers(lines: list[str], headings: list[tuple[int, str, int]]) -> str | None:
    catalog_line = _find_heading_line(headings, '目录')
    description_line = _find_heading_line(headings, '课程描述')
    if catalog_line is None or description_line is None or description_line >= catalog_line:
        return None

    overview_end_line = catalog_line
    for line_no in range(description_line + 1, catalog_line):
        raw = lines[line_no].strip()
        if raw in {'---', '***', '___'}:
            overview_end_line = line_no
            break

    overview_lines = lines[description_line + 1:overview_end_line]
    if not any(line.strip() for line in overview_lines):
        return None

    overview = '\n'.join(line.rstrip() for line in overview_lines)
    overview = re.sub(r'^\s*\n+', '', overview, count=1)
    overview = re.sub(r'\n{3,}', '\n\n', overview)
    return overview.strip() or None


def _extract_outline_by_markers(
    lines: list[str],
    headings: list[tuple[int, str, int]],
    script_path: Path,
    text: str
) -> list[SectionSpec]:
    catalog_line = _find_heading_line(headings, '目录')
    content_line = _find_heading_line(headings, '完整字幕内容', after_line=catalog_line) if catalog_line is not None else None
    if content_line is None and catalog_line is not None:
        content_line = _find_heading_line(headings, '完整字幕', after_line=catalog_line)

    if catalog_line is None or content_line is None or catalog_line >= content_line:
        return []

    outline_lines = lines[catalog_line + 1:content_line]
    sections: list[SectionSpec] = []
    current: SectionSpec | None = None
    global_lecture_index = 1

    for raw in outline_lines:
        line = raw.strip()
        if not line:
            continue

        section_match = re.match(r'^###\s+(.+?)\s*$', line)
        if section_match:
            section_title = section_match.group(1).strip()
            section_order = len(sections) + 1
            current = SectionSpec(
                order_no=section_order,
                title=section_title,
                title_zh=None,
                source_script_path=str(script_path),
                lectures=[]
            )
            sections.append(current)
            continue

        lecture_match = re.match(r'^\s*[-*]\s+(.+)$', raw)
        if lecture_match:
            lecture_title = _clean_outline_lecture_title(lecture_match.group(1))
            if not lecture_title:
                continue

            if current is None:
                current = SectionSpec(
                    order_no=1,
                    title='第1章：课程导论',
                    title_zh='第1章：课程导论',
                    source_script_path=str(script_path),
                    lectures=[]
                )
                sections.append(current)
            parsed_order = _extract_outline_lecture_order(lecture_match.group(1))
            lecture_index = parsed_order if parsed_order is not None else global_lecture_index
            current.lectures.append(
                LectureSpec(
                    order_no=lecture_index,
                    title=lecture_title,
                    title_zh=None,
                    source_script_path=str(script_path),
                    raw_excerpt=text[:1800]
                )
            )
            if parsed_order is not None and parsed_order >= global_lecture_index:
                global_lecture_index = parsed_order + 1
            else:
                global_lecture_index += 1

    return [section for section in sections if section.lectures]


def _pick_heading_levels(levels: set[int]) -> tuple[int, int] | None:
    if 2 in levels and 3 in levels:
        return 2, 3
    if 1 in levels and 2 in levels:
        return 1, 2

    ordered = sorted(levels)
    for level in ordered:
        if level + 1 in levels:
            return level, level + 1

    if len(ordered) >= 2:
        return ordered[0], ordered[1]

    return None


def _extract_overview_markdown(text: str, headings: list[tuple[int, str, int]], section_level: int | None) -> str | None:
    lines = text.splitlines()
    first_section_line: int | None = None
    if section_level is not None:
        first_section_line = next((line_no for level, _, line_no in headings if level == section_level), None)

    overview_lines = lines[:first_section_line] if first_section_line is not None else lines[:120]
    cleaned_lines = [
        line.rstrip()
        for line in overview_lines
        if not re.match(r'^\s{0,3}#{1,6}\s+', line)
    ]
    overview = '\n'.join(cleaned_lines).strip()
    if not overview:
        return None

    overview = re.sub(r'\n{3,}', '\n\n', overview)
    return overview[:2200]


def _parse_markdown_course(script_path: Path) -> MarkdownParseResult:
    text = script_path.read_text(encoding='utf-8', errors='ignore')
    lines = text.splitlines()
    headings = _extract_headings(text)

    overview_by_markers = _extract_overview_by_markers(lines, headings)
    marker_sections = _extract_outline_by_markers(lines, headings, script_path, text)
    if marker_sections:
        levels = {level for level, _, _ in headings}
        picked_levels = _pick_heading_levels(levels)
        section_level = picked_levels[0] if picked_levels else None
        fallback_overview = _extract_overview_markdown(text, headings, section_level)
        return MarkdownParseResult(
            sections=marker_sections,
            overview_markdown=overview_by_markers or fallback_overview
        )

    levels = {level for level, _, _ in headings}
    picked_levels = _pick_heading_levels(levels)
    section_level = picked_levels[0] if picked_levels else None
    lecture_level = picked_levels[1] if picked_levels else None
    overview_markdown = overview_by_markers or _extract_overview_markdown(text, headings, section_level)

    sections: list[SectionSpec] = []
    current: SectionSpec | None = None
    global_lecture_index = 1

    if section_level is None or lecture_level is None:
        return MarkdownParseResult(sections=[], overview_markdown=overview_markdown)

    for level, title, _ in headings:
        if level == section_level:
            section_order = len(sections) + 1
            current = SectionSpec(
                order_no=section_order,
                title=title,
                title_zh=None,
                source_script_path=str(script_path),
                lectures=[]
            )
            sections.append(current)
            continue

        if level != lecture_level:
            continue

        if current is None:
            current = SectionSpec(
                order_no=1,
                title='第1章：课程导论',
                title_zh='第1章：课程导论',
                source_script_path=str(script_path),
                lectures=[]
            )
            sections.append(current)

        current.lectures.append(
            LectureSpec(
                order_no=global_lecture_index,
                title=title,
                title_zh=None,
                source_script_path=str(script_path),
                raw_excerpt=text[:1800]
            )
        )
        global_lecture_index += 1

    valid = [section for section in sections if section.lectures]
    return MarkdownParseResult(sections=valid, overview_markdown=overview_markdown)


def _parse_markdown_structure(script_path: Path) -> list[SectionSpec]:
    return _parse_markdown_course(script_path).sections


def _find_captions_dir(course_dir: Path) -> Path | None:
    candidates = [path for path in course_dir.iterdir() if path.is_dir() and ('captions' in path.name.lower() or 'plain_text' in path.name.lower())]
    if not candidates:
        return None
    candidates.sort(key=lambda item: len(item.name))
    return candidates[0]


def _fallback_from_captions(course_dir: Path) -> list[SectionSpec]:
    captions_dir = _find_captions_dir(course_dir)
    if captions_dir is None:
        return []

    txt_files = [f for f in captions_dir.glob('*.txt') if f.is_file()]
    txt_files.sort(key=lambda item: (_extract_numeric_prefix(item.name), item.name.lower()))

    lectures = []
    for index, txt in enumerate(txt_files, start=1):
        raw_text = _read_excerpt(txt, limit=2800)
        first_line = next((ln.strip() for ln in raw_text.splitlines() if ln.strip()), txt.stem)
        title = re.sub(r'^\d+[_\-\s]*', '', first_line)[:80] or txt.stem
        lectures.append(
            LectureSpec(
                order_no=index,
                title=title,
                title_zh=None,
                source_script_path=str(txt),
                raw_excerpt=raw_text
            )
        )

    if not lectures:
        return []

    return [
        SectionSpec(
            order_no=1,
            title='第1章：课程章节',
            title_zh='第1章：课程章节',
            source_script_path=str(captions_dir),
            lectures=lectures
        )
    ]


def _overview_from_specs(specs: list[SectionSpec]) -> str | None:
    if not specs:
        return None
    first_lecture = specs[0].lectures[0] if specs[0].lectures else None
    if first_lecture is None or not first_lecture.raw_excerpt:
        return None
    lines = [line.strip() for line in first_lecture.raw_excerpt.splitlines() if line.strip()]
    if not lines:
        return None
    joined = '\n'.join(lines[:8]).strip()
    return joined[:1200] if joined else None


_ZH_PATTERN = re.compile(r'[\u4e00-\u9fff]')
_EN_PATTERN = re.compile(r'[A-Za-z]')
_TITLE_PAIR_ID_RE = re.compile(r'^(S:\d+|L:\d+:\d+)$')

_OVERVIEW_SYSTEM_PROMPT = (
    'Role: 中文技术图书编辑（出版风格）\n'
    'Task: 将课程原始简介重构为符合中文技术读者阅读习惯的“课程导读”\n'
    'Rules:\n'
    '1) 保留事实与技术术语，不编造；\n'
    '2) 去营销口号与平台宣传腔，改为专业、克制、清晰的书面表达；\n'
    '3) 术语保留英文锚点（如 React、Next.js、Redux Toolkit）；\n'
    '4) 保留原有 Markdown 段落/列表结构，不新增无关标题；\n'
    '5) 禁止出现视频来源、讲师身份、平台信息暴露语句；\n'
    '6) 仅输出可入库 Markdown 正文，不输出解释。'
)

_TITLE_SYSTEM_PROMPT = (
    '你是中文技术图书目录编辑。\n'
    '把英文标题改写为中文目录标题，要求自然、专业、可读，避免直译腔与营销腔。\n'
    '保留关键技术词（React、Next.js、Redux、TypeScript 等）。\n'
    '输出格式必须严格为：id<TAB>中文标题。\n'
    '禁止输出任何额外文字，禁止修改 id，禁止漏行。'
)


def _looks_english(text: str | None) -> bool:
    if not text:
        return False
    cleaned = text.strip()
    if not cleaned:
        return False
    if _ZH_PATTERN.search(cleaned):
        return False
    return bool(_EN_PATTERN.search(cleaned))


def _translate_text(
    session: Session,
    text: str,
    *,
    markdown: bool = False,
    use_cache: bool = True
) -> str:
    source = (text or '').strip()
    if not source:
        return source
    if not _looks_english(source):
        return source

    system_prompt = (
        _OVERVIEW_SYSTEM_PROMPT
        if markdown else
        (
            '你是中文技术图书目录编辑。'
            '请将英文标题改写为简洁自然的中文标题，保留关键技术词，输出仅一行。'
        )
    )
    if markdown:
        user_prompt = (
            '请把以下英文课程简介重写为中文技术书“课程导读”。\n'
            '要求：\n'
            '1) 保留 Markdown 段落/列表结构，不新增无关标题；\n'
            '2) 以“学习路径 + 能力边界 + 项目实践范围”组织信息；\n'
            '3) 保留数字与范围信息（如 16 小时、10+ 项目）；\n'
            '4) 禁止“讲师说/视频中/平台课程”等来源暴露表达；\n'
            '5) 用中文技术书口吻，不要广告文案口吻；\n'
            '6) 输出仅 Markdown 正文。\n\n'
            f'{source}'
        )
    else:
        user_prompt = (
            '请将以下标题改写成中文目录标题（不是逐词翻译），输出仅一行：\n\n'
            f'{source}'
        )

    try:
        result = complete_cached(
            session=session,
            redis_client=redis_client,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            model=(settings.llm_model_for_role('writer') if markdown else settings.llm_model_for_role('reviewer')),
            role=('writer' if markdown else 'reviewer'),
            use_cache=use_cache,
            temperature=(settings.llm_temperature_for_role('writer') if markdown else settings.llm_temperature_for_role('reviewer'))
        )
    except Exception:
        return source

    translated = (result.content or '').strip()
    if not translated:
        return source
    if not markdown:
        translated = translated.splitlines()[0].strip()
        translated = _clean_localized_title(translated)
    else:
        translated = _normalize_localized_markdown(translated)
    return translated or source


def _parse_title_pairs_response(content: str) -> dict[str, str]:
    raw = (content or '').strip()
    if not raw:
        return {}
    if raw.startswith('```'):
        raw = re.sub(r'^```(?:text|txt|tsv|markdown)?\s*', '', raw)
        raw = re.sub(r'\s*```$', '', raw)

    result: dict[str, str] = {}
    for line in raw.splitlines():
        normalized = line.strip()
        if not normalized:
            continue
        normalized = re.sub(r'^[\-\*\d\.\)\s]+', '', normalized).strip()
        pair_match = re.match(r'^(S:\d+|L:\d+:\d+)\s*(?:\t|\||:|：)\s*(.+)$', normalized)
        if pair_match:
            key = pair_match.group(1).strip().strip('`')
            value = pair_match.group(2).strip().strip('`')
            if _TITLE_PAIR_ID_RE.match(key) and value:
                result[key] = _clean_localized_title(value)
            continue
        if '\t' in normalized:
            key, value = normalized.split('\t', 1)
            key = key.strip().strip('`')
            value = value.strip().strip('`')
            if _TITLE_PAIR_ID_RE.match(key) and value:
                result[key] = _clean_localized_title(value)
    return result


def _normalize_localized_markdown(text: str) -> str:
    source = (text or '').strip()
    if not source:
        return source
    lines = [line.rstrip() for line in source.splitlines()]
    normalized: list[str] = []
    blank_count = 0
    for line in lines:
        if line.strip():
            blank_count = 0
            normalized.append(line)
            continue
        blank_count += 1
        if blank_count <= 2:
            normalized.append('')
    return '\n'.join(normalized).strip()


def _clean_localized_title(text: str) -> str:
    title = (text or '').strip()
    title = re.sub(r'^\s*(?:[-*•]|\d{1,3}[.)、:：-])\s*', '', title)
    title = re.sub(r'\s+', ' ', title).strip()
    title = title.strip('`"“”')
    return title[:220]


def _translate_course_specs(
    session: Session,
    course_name: str,
    overview_markdown: str | None,
    specs: list[SectionSpec],
    *,
    translate_overview: bool,
    use_cache: bool = True
) -> tuple[str | None, list[SectionSpec]]:
    overview_zh = (
        _translate_text(session, overview_markdown or '', markdown=True, use_cache=use_cache)
        if translate_overview and overview_markdown else None
    )

    needs_outline_translation = any(
        _looks_english(section.title) or any(_looks_english(lecture.title) for lecture in section.lectures)
        for section in specs
    )
    if not needs_outline_translation:
        return (
            overview_zh,
            [
                SectionSpec(
                    order_no=section.order_no,
                    title=section.title,
                    title_zh=section.title_zh or section.title,
                    source_script_path=section.source_script_path,
                    lectures=[
                        LectureSpec(
                            order_no=lecture.order_no,
                            title=lecture.title,
                            title_zh=lecture.title_zh or lecture.title,
                            source_script_path=lecture.source_script_path,
                            raw_excerpt=lecture.raw_excerpt
                        )
                        for lecture in section.lectures
                    ]
                )
                for section in specs
            ]
        )

    title_pairs: list[tuple[str, str]] = []
    for section in specs:
        if _looks_english(section.title):
            title_pairs.append((f'S:{section.order_no}', section.title))
        for lecture in section.lectures:
            if _looks_english(lecture.title):
                title_pairs.append((f'L:{section.order_no}:{lecture.order_no}', lecture.title))

    translated_title_map: dict[str, str] = {}
    if title_pairs:
        # Keep per-request localization bounded to avoid long blocking on very large courses.
        max_pairs_per_request = 160
        title_pairs = title_pairs[:max_pairs_per_request]
        system_prompt = _TITLE_SYSTEM_PROMPT
        chunk_size = 80
        for index in range(0, len(title_pairs), chunk_size):
            chunk = title_pairs[index:index + chunk_size]
            raw_lines = '\n'.join(f'{item_id}\t{title}' for item_id, title in chunk)
            user_prompt = (
                f'课程名：{course_name}\n'
                '请把以下标题改写成中文目录标题。要求：\n'
                '1) 中文自然、简洁；\n'
                '2) 不要机械逐词翻译；\n'
                '3) 不新增编号，不加解释；\n'
                '4) 严格按 `id<TAB>中文标题` 输出。\n\n'
                f'{raw_lines}'
            )
            try:
                result = complete_cached(
                    session=session,
                    redis_client=redis_client,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    model=settings.llm_model_for_role('reviewer'),
                    role='reviewer',
                    use_cache=use_cache,
                    temperature=settings.llm_temperature_for_role('reviewer')
                )
                translated_title_map.update(_parse_title_pairs_response(result.content))
            except Exception:
                continue

    localized_specs: list[SectionSpec] = []
    fallback_title_budget = 24
    for section in specs:
        section_title_zh = translated_title_map.get(f'S:{section.order_no}')
        if not section_title_zh and _looks_english(section.title) and fallback_title_budget > 0:
            section_title_zh = _translate_text(session, section.title, markdown=False, use_cache=use_cache)
            fallback_title_budget -= 1

        localized_lectures: list[LectureSpec] = []
        for lecture in section.lectures:
            lecture_title_zh = translated_title_map.get(f'L:{section.order_no}:{lecture.order_no}')
            if not lecture_title_zh and _looks_english(lecture.title) and fallback_title_budget > 0:
                lecture_title_zh = _translate_text(session, lecture.title, markdown=False, use_cache=use_cache)
                fallback_title_budget -= 1
            localized_lectures.append(
                LectureSpec(
                    order_no=lecture.order_no,
                    title=lecture.title,
                    title_zh=lecture_title_zh,
                    source_script_path=lecture.source_script_path,
                    raw_excerpt=lecture.raw_excerpt
                )
            )

        localized_specs.append(
            SectionSpec(
                order_no=section.order_no,
                title=section.title,
                title_zh=section_title_zh,
                source_script_path=section.source_script_path,
                lectures=localized_lectures
            )
        )

    return overview_zh, localized_specs


def localize_course_records(session: Session, course: Course) -> bool:
    sections = session.scalars(
        select(Section).where(Section.course_id == course.id).order_by(Section.order_no)
    ).all()
    if not sections and not course.overview_markdown:
        return False

    needs_overview = bool(course.overview_markdown and course.overview_markdown_zh is None and _looks_english(course.overview_markdown))
    lecture_rows: dict = defaultdict(list)
    all_lectures = session.scalars(
        select(Lecture).where(Lecture.course_id == course.id).order_by(Lecture.section_id, Lecture.order_no)
    ).all()
    for lecture in all_lectures:
        lecture_rows[lecture.section_id].append(lecture)

    needs_outline = False
    specs: list[SectionSpec] = []

    for section in sections:
        lectures = lecture_rows.get(section.id, [])
        if section.title_zh is None and _looks_english(section.title):
            needs_outline = True
        lecture_specs: list[LectureSpec] = []
        for lecture in lectures:
            if lecture.title_zh is None and _looks_english(lecture.title):
                needs_outline = True
            lecture_specs.append(
                LectureSpec(
                    order_no=lecture.order_no,
                    title=lecture.title,
                    title_zh=lecture.title_zh,
                    source_script_path=lecture.source_script_path,
                    raw_excerpt=lecture.raw_source_excerpt
                )
            )
        specs.append(
            SectionSpec(
                order_no=section.order_no,
                title=section.title,
                title_zh=section.title_zh,
                source_script_path=section.source_script_path,
                lectures=lecture_specs
            )
        )

    if not needs_overview and not needs_outline:
        return False

    overview_zh, localized_specs = _translate_course_specs(
        session,
        course.name,
        course.overview_markdown,
        specs,
        translate_overview=needs_overview,
        use_cache=True
    )
    if needs_overview and overview_zh:
        course.overview_markdown_zh = overview_zh

    localized_map = {section.order_no: section for section in localized_specs}
    for section in sections:
        localized_section = localized_map.get(section.order_no)
        if localized_section and section.title_zh is None and localized_section.title_zh:
            section.title_zh = localized_section.title_zh
        lecture_map = {lecture.order_no: lecture for lecture in (localized_section.lectures if localized_section else [])}
        for lecture in lecture_rows.get(section.id, []):
            if lecture.title_zh is not None:
                continue
            localized_lecture = lecture_map.get(lecture.order_no)
            if localized_lecture and localized_lecture.title_zh:
                lecture.title_zh = localized_lecture.title_zh

    session.flush()
    return True


def _build_course_specs_from_db(session: Session, course: Course) -> list[SectionSpec]:
    sections = session.scalars(
        select(Section).where(Section.course_id == course.id).order_by(Section.order_no)
    ).all()
    lectures_by_section: dict = defaultdict(list)
    lectures = session.scalars(
        select(Lecture).where(Lecture.course_id == course.id).order_by(Lecture.section_id, Lecture.order_no)
    ).all()
    for lecture in lectures:
        lectures_by_section[lecture.section_id].append(lecture)

    specs: list[SectionSpec] = []
    for section in sections:
        lecture_specs: list[LectureSpec] = []
        for lecture in lectures_by_section.get(section.id, []):
            lecture_specs.append(
                LectureSpec(
                    order_no=lecture.order_no,
                    title=lecture.title,
                    title_zh=lecture.title_zh,
                    source_script_path=lecture.source_script_path,
                    raw_excerpt=lecture.raw_source_excerpt
                )
            )
        specs.append(
            SectionSpec(
                order_no=section.order_no,
                title=section.title,
                title_zh=section.title_zh,
                source_script_path=section.source_script_path,
                lectures=lecture_specs
            )
        )
    return specs


def regenerate_course_overview(session: Session, course: Course, *, use_cache: bool = False) -> str | None:
    specs = _build_course_specs_from_db(session, course)
    source = (course.overview_markdown or '').strip() or (_overview_from_specs(specs) or '').strip()
    if not source:
        return None
    translated = _translate_text(session, source, markdown=True, use_cache=use_cache).strip()
    if not translated:
        return None
    course.overview_markdown_zh = translated
    course.updated_at = datetime.utcnow()
    session.flush()
    return translated


def regenerate_course_outline(
    session: Session,
    course: Course,
    *,
    use_cache: bool = False
) -> tuple[int, int]:
    specs = _build_course_specs_from_db(session, course)
    if not specs:
        return 0, 0
    _, localized_specs = _translate_course_specs(
        session,
        course.name,
        None,
        specs,
        translate_overview=False,
        use_cache=use_cache
    )
    localized_map = {section.order_no: section for section in localized_specs}
    section_rows = session.scalars(
        select(Section).where(Section.course_id == course.id).order_by(Section.order_no)
    ).all()
    lecture_rows = session.scalars(
        select(Lecture).where(Lecture.course_id == course.id)
    ).all()
    lecture_map: dict[tuple[int, int], Lecture] = {}
    section_order_map = {section.id: section.order_no for section in section_rows}
    for lecture in lecture_rows:
        section_order = section_order_map.get(lecture.section_id)
        if section_order is None:
            continue
        lecture_map[(section_order, lecture.order_no)] = lecture

    section_updated = 0
    lecture_updated = 0
    for section in section_rows:
        localized_section = localized_map.get(section.order_no)
        if localized_section is None:
            continue
        next_section_title = (localized_section.title_zh or section.title).strip()
        if next_section_title and section.title_zh != next_section_title:
            section.title_zh = next_section_title
            section.updated_at = datetime.utcnow()
            section_updated += 1
        lecture_localized_map = {lecture.order_no: lecture for lecture in localized_section.lectures}
        for order_no, localized_lecture in lecture_localized_map.items():
            lecture = lecture_map.get((section.order_no, order_no))
            if lecture is None:
                continue
            next_lecture_title = (localized_lecture.title_zh or lecture.title).strip()
            if next_lecture_title and lecture.title_zh != next_lecture_title:
                lecture.title_zh = next_lecture_title
                lecture.updated_at = datetime.utcnow()
                lecture_updated += 1

    if section_updated > 0 or lecture_updated > 0:
        course.updated_at = datetime.utcnow()
    session.flush()
    return section_updated, lecture_updated


def _sync_sections_and_lectures(session: Session, course: Course, specs: Iterable[SectionSpec]) -> tuple[int, int]:
    section_count = 0
    lecture_count = 0

    existing_sections = {
        section.order_no: section
        for section in session.scalars(select(Section).where(Section.course_id == course.id)).all()
    }
    touched_section_ids = set()

    for section_spec in specs:
        section = existing_sections.get(section_spec.order_no)
        if section is None:
            section = Section(
                tenant_id=course.tenant_id,
                course_id=course.id,
                order_no=section_spec.order_no,
                title=section_spec.title,
                title_zh=section_spec.title_zh,
                source_script_path=section_spec.source_script_path,
                status='READY'
            )
            session.add(section)
            session.flush()
        else:
            section.tenant_id = course.tenant_id
            section.title = section_spec.title
            if section_spec.title_zh is not None:
                section.title_zh = section_spec.title_zh
            section.source_script_path = section_spec.source_script_path

        section_count += 1
        touched_section_ids.add(section.id)

        existing_lectures = {
            lecture.order_no: lecture
            for lecture in session.scalars(select(Lecture).where(Lecture.section_id == section.id)).all()
        }
        touched_lecture_ids = set()

        for lecture_spec in section_spec.lectures:
            lecture = existing_lectures.get(lecture_spec.order_no)
            if lecture is None:
                lecture = Lecture(
                    tenant_id=course.tenant_id,
                    section_id=section.id,
                    course_id=course.id,
                    order_no=lecture_spec.order_no,
                    title=lecture_spec.title,
                    title_zh=lecture_spec.title_zh,
                    english_title=None,
                    source_script_path=lecture_spec.source_script_path,
                    raw_source_excerpt=lecture_spec.raw_excerpt,
                    status='READY'
                )
                session.add(lecture)
                session.flush()
            else:
                lecture.tenant_id = course.tenant_id
                lecture.title = lecture_spec.title
                if lecture_spec.title_zh is not None:
                    lecture.title_zh = lecture_spec.title_zh
                lecture.source_script_path = lecture_spec.source_script_path
                lecture.raw_source_excerpt = lecture_spec.raw_excerpt
                if lecture.generated_content is None and lecture.status in {'QUEUED', 'RUNNING'}:
                    lecture.status = 'READY'

            lecture_count += 1
            touched_lecture_ids.add(lecture.id)

        for lecture in existing_lectures.values():
            if lecture.id not in touched_lecture_ids:
                session.delete(lecture)

    for section in existing_sections.values():
        if section.id not in touched_section_ids:
            session.delete(section)

    return section_count, lecture_count


def run_scan(
    session: Session,
    source_root: str,
    on_progress: Callable[[dict[str, int | str]], None] | None = None
) -> dict[str, int]:
    root_path = Path(source_root)
    if not root_path.exists():
        if on_progress:
            on_progress(
                {
                    'status': 'FAILED',
                    'phase': 'discover',
                    'message': f'目录不存在: {source_root}',
                    'totalCategories': 0,
                    'scannedCategories': 0,
                    'totalCourses': 0,
                    'scannedCourses': 0
                }
            )
        return {'categories': 0, 'courses': 0, 'sections': 0, 'lectures': 0}

    category_dirs = sorted([p for p in root_path.iterdir() if p.is_dir()], key=lambda p: p.name.lower())
    total_categories = len(category_dirs)
    total_courses = 0
    for category_dir in category_dirs:
        total_courses += len([p for p in category_dir.iterdir() if p.is_dir()])

    scanned_categories = 0
    scanned_courses = 0

    if on_progress:
        on_progress(
            {
                'status': 'RUNNING',
                'phase': 'discover',
                'message': '正在扫描目录结构',
                'totalCategories': total_categories,
                'scannedCategories': scanned_categories,
                'totalCourses': total_courses,
                'scannedCourses': scanned_courses
            }
        )

    category_count = 0
    course_count = 0
    section_count = 0
    lecture_count = 0
    touched_category_ids = set()
    tenant = session.scalar(select(Tenant).where(Tenant.slug == settings.auth_default_tenant_slug))
    tenant_id = tenant.id if tenant else None

    for category_dir in category_dirs:
        category = session.scalar(
            select(Category).where(Category.name == category_dir.name, Category.tenant_id == tenant_id)
        )
        if category is None:
            category = Category(
                tenant_id=tenant_id,
                name=category_dir.name,
                directory_path=str(category_dir),
                sort_order=category_count + 1
            )
            session.add(category)
            session.flush()
        else:
            category.tenant_id = tenant_id
            category.directory_path = str(category_dir)
            category.sort_order = category_count + 1

        category_count += 1
        touched_category_ids.add(category.id)
        touched_course_ids = set()

        course_dirs = sorted([p for p in category_dir.iterdir() if p.is_dir()], key=lambda p: p.name.lower())
        for course_dir in course_dirs:
            course = session.scalar(
                select(Course).where(
                    Course.category_id == category.id,
                    Course.name == course_dir.name,
                    Course.tenant_id == tenant_id
                )
            )
            full_script = _pick_best_script(course_dir, course_dir.name)

            if course is None:
                course = Course(
                    tenant_id=tenant_id,
                    category_id=category.id,
                    name=course_dir.name,
                    directory_path=str(course_dir),
                    full_script_path=str(full_script) if full_script else None,
                    status='READY'
                )
                session.add(course)
                session.flush()
            else:
                course.tenant_id = tenant_id
                course.directory_path = str(course_dir)
                course.full_script_path = str(full_script) if full_script else None

            markdown_result = _parse_markdown_course(full_script) if full_script else MarkdownParseResult([], None)
            specs = markdown_result.sections
            overview = markdown_result.overview_markdown
            outline_source = 'markdown' if specs else 'none'
            if not specs:
                specs = _fallback_from_captions(course_dir)
                outline_source = 'captions' if specs else 'none'
                if not overview:
                    overview = _overview_from_specs(specs)

            sections_added, lectures_added = _sync_sections_and_lectures(session, course, specs)
            course.overview_markdown = overview
            if course.overview_markdown_zh is None and overview and not _looks_english(overview):
                course.overview_markdown_zh = overview
            course.outline_source = outline_source
            course_count += 1
            section_count += sections_added
            lecture_count += lectures_added
            touched_course_ids.add(course.id)
            scanned_courses += 1

            if on_progress:
                on_progress(
                    {
                        'status': 'RUNNING',
                        'phase': 'sync_courses',
                        'message': f'已解析课程：{course_dir.name}',
                        'totalCategories': total_categories,
                        'scannedCategories': scanned_categories,
                        'totalCourses': total_courses,
                        'scannedCourses': scanned_courses
                    }
                )

        stale_courses = session.scalars(
            select(Course).where(Course.category_id == category.id, Course.tenant_id == tenant_id)
        ).all()
        for stale_course in stale_courses:
            if stale_course.id not in touched_course_ids:
                session.delete(stale_course)

        scanned_categories += 1
        if on_progress:
            on_progress(
                {
                    'status': 'RUNNING',
                    'phase': 'sync_categories',
                    'message': f'已完成分类：{category_dir.name}',
                    'totalCategories': total_categories,
                    'scannedCategories': scanned_categories,
                    'totalCourses': total_courses,
                    'scannedCourses': scanned_courses
                }
            )

    stale_categories = session.scalars(select(Category).where(Category.tenant_id == tenant_id)).all()
    for stale_category in stale_categories:
        if stale_category.id not in touched_category_ids:
            session.delete(stale_category)

    result = {
        'categories': category_count,
        'courses': course_count,
        'sections': section_count,
        'lectures': lecture_count
    }
    if on_progress:
        on_progress(
            {
                'status': 'COMPLETED',
                'phase': 'done',
                'message': '扫描完成',
                'totalCategories': total_categories,
                'scannedCategories': scanned_categories,
                'totalCourses': total_courses,
                'scannedCourses': scanned_courses
            }
        )
    return result
