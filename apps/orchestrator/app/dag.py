from __future__ import annotations

import hashlib
import time
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from redis import Redis
from sqlalchemy import select

from app.cache import get_segment_cache, set_segment_cache
from app.config import settings
from app.content_postprocess import strip_book_navigation
from app.db import get_session
from app.llm_client import complete_cached
from app.models import AgentMemory, Course
from app.prompts import PromptContext, SYSTEM_PROMPT, build_user_prompt
from app.quality import ensure_bridge_paragraph, evaluate_markdown


class DAGState(TypedDict, total=False):
    course_id: str
    chapter_title: str
    lecture_title: str
    english_title: str
    source_excerpt: str
    previous_lecture_title: str
    previous_lecture_tail: str
    next_lecture_title: str
    next_lecture_focus: str
    chief_guidance: str
    course_memory: str
    memory_glossary: str
    structure_outline: str
    draft: str
    polished_draft: str
    styled_draft: str
    final_markdown: str
    quality_score: float
    quality_issues: list[str]
    passed: bool
    needs_review: bool
    skip_polisher: bool
    token_in: int
    token_out: int
    cost_usd: float
    trace_id: str
    retry_count: int
    writer_token_in: int
    writer_token_out: int
    writer_cost_usd: float
    polisher_token_in: int
    polisher_token_out: int
    polisher_cost_usd: float
    style_token_in: int
    style_token_out: int
    style_cost_usd: float
    formatter_token_in: int
    formatter_token_out: int
    formatter_cost_usd: float
    parser_token_in: int
    parser_token_out: int
    parser_cost_usd: float
    struct_token_in: int
    struct_token_out: int
    struct_cost_usd: float


def _cache_key(prefix: str, state: DAGState) -> str:
    raw = f"{state.get('course_id')}::{state.get('chapter_title')}::{state.get('lecture_title')}"
    digest = hashlib.sha256(raw.encode('utf-8')).hexdigest()
    return f'{prefix}:{state.get("course_id")}:{digest}'


def build_graph(redis_client: Redis, bypass_prompt_cache: bool = False):
    workflow = StateGraph(DAGState)

    def _get_segment(key: str) -> dict | None:
        with get_session() as session:
            return get_segment_cache(session, key)

    def _set_segment(key: str, stage_name: str, payload: dict) -> None:
        with get_session() as session:
            set_segment_cache(session, key, stage_name, payload)

    def _complete(system_prompt: str, user_prompt: str, model: str, role: str, temperature: float):
        # LangGraph may run sibling nodes concurrently; use isolated DB sessions per call.
        with get_session() as session:
            return complete_cached(
                session,
                redis_client,
                system_prompt,
                user_prompt,
                model=model,
                role=role,
                use_cache=not bypass_prompt_cache,
                temperature=temperature
            )

    def _merge_memory(state: DAGState) -> str:
        parts = [state.get('chief_guidance', ''), state.get('course_memory', '')]
        merged = '；'.join([p for p in parts if p]).strip('；')
        return merged

    def _timed(node_fn):
        def wrapped(state: DAGState) -> DAGState:
            started = time.monotonic()
            patch = node_fn(state)
            if not isinstance(patch, dict):
                patch = {}
            patch['__duration_sec'] = round(max(time.monotonic() - started, 0.0), 3)
            return patch
        return wrapped

    def chief_editor(state: DAGState) -> DAGState:
        return {'chief_guidance': '全书保持术语一致、论证递进、避免来源泄露。'}

    def knowledge_parser(state: DAGState) -> DAGState:
        key = _cache_key('segment:knowledge', state)
        cached = _get_segment(key)
        if cached:
            return {'source_excerpt': cached.get('source_excerpt', state['source_excerpt'])}

        fallback = state['source_excerpt'][:3000]
        prompt = (
            '你是技术书稿知识萃取器。请从原始片段中提取可写作的知识骨架，'
            '删除口语废话与来源暴露信息，保留关键定义、步骤、边界、结论。'
            '输出纯文本，不要加标题。\n\n'
            f"{state['source_excerpt'][:10000]}"
        )
        try:
            result = _complete(
                SYSTEM_PROMPT,
                prompt,
                model=settings.llm_model_for_role('parser'),
                role='parser',
                temperature=settings.llm_temperature_for_role('parser')
            )
            parsed = (result.content or '').strip() or fallback
            _set_segment(key, 'KnowledgeParser', {'source_excerpt': parsed})
            return {
                'source_excerpt': parsed,
                'parser_token_in': result.token_in,
                'parser_token_out': result.token_out,
                'parser_cost_usd': result.cost_usd
            }
        except Exception:
            _set_segment(key, 'KnowledgeParser', {'source_excerpt': fallback})
            return {'source_excerpt': fallback}

    def context_keeper(state: DAGState) -> DAGState:
        with get_session() as session:
            memory = session.scalar(select(AgentMemory).where(AgentMemory.course_id == state['course_id']))
            if memory:
                return {
                    'course_memory': '；'.join(memory.terminology.keys())[:500]
                }

            course = session.scalar(select(Course).where(Course.id == state['course_id']))
            style = {
                'tone': '中文出版级专业表达',
                'bridge_required': True,
                'bilingual_anchor_required': True
            }
            memory = AgentMemory(course_id=state['course_id'], terminology={}, core_knowledge={}, previous_summary=None, style_guide=style)
            session.add(memory)
            session.flush()
            _ = course
            return {'course_memory': ''}

    def struct_designer(state: DAGState) -> DAGState:
        key = _cache_key('segment:structure', state)
        cached = _get_segment(key)
        if cached:
            return {'structure_outline': cached['outline']}

        fallback_outline = (
            f"## {state['chapter_title']}\n\n"
            f"### {state['lecture_title']} ({state['english_title']})\n"
            # "- 定义\n- 内部机制\n- 使用方式\n- 边界条件\n- 常见误区\n- 与下一节的依赖关系"
        )
        prompt = (
            '请为当前小节生成“可直接写作”的结构化提纲，要求：\n'
            '1) 第一行必须是 ## 大章节标题\n'
            '2) 第二行必须是 ### 小节标题 (English)\n'
            # '3) 后续用列表给出 4-8 个要点：定义、内部机制、使用方式、边界条件、常见误区、与下一节的依赖关系\n'
            '4) 输出纯 Markdown。\n\n'
            f'大章节：{state["chapter_title"]}\n'
            f'小节：{state["lecture_title"]} ({state["english_title"]})\n'
            f'知识骨架：\n{state["source_excerpt"][:6000]}'
        )
        try:
            result = _complete(
                SYSTEM_PROMPT,
                prompt,
                model=settings.llm_model_for_role('struct'),
                role='struct',
                temperature=settings.llm_temperature_for_role('struct')
            )
            outline = strip_book_navigation((result.content or '').strip())
            if '## ' not in outline or '### ' not in outline:
                outline = fallback_outline
            _set_segment(key, 'StructDesigner', {'outline': outline})
            return {
                'structure_outline': outline,
                'struct_token_in': result.token_in,
                'struct_token_out': result.token_out,
                'struct_cost_usd': result.cost_usd
            }
        except Exception:
            _set_segment(key, 'StructDesigner', {'outline': fallback_outline})
            return {'structure_outline': fallback_outline}

    def content_writer(state: DAGState) -> DAGState:
        prompt = build_user_prompt(
            PromptContext(
                chapter_title=state['chapter_title'],
                lecture_title=state['lecture_title'],
                english_title=state['english_title'],
                source_excerpt=state['source_excerpt'],
                memory_glossary=_merge_memory(state),
                previous_lecture_title=state.get('previous_lecture_title'),
                previous_lecture_tail=state.get('previous_lecture_tail'),
                next_lecture_title=state.get('next_lecture_title'),
                next_lecture_focus=state.get('next_lecture_focus')
            )
        )
        result = _complete(
            SYSTEM_PROMPT,
            prompt,
            model=settings.llm_model_for_role('writer'),
            role='writer',
            temperature=settings.llm_temperature_for_role('writer')
        )
        return {
            'draft': strip_book_navigation(result.content),
            'writer_token_in': result.token_in,
            'writer_token_out': result.token_out,
            'writer_cost_usd': result.cost_usd
        }

    def pre_quality(state: DAGState) -> DAGState:
        quality = evaluate_markdown(state['draft'], expected_next_title=state.get('next_lecture_title'))
        return {
            'quality_score': quality.score,
            'quality_issues': quality.issues,
            'skip_polisher': quality.score >= 0.9
        }

    def language_polisher(state: DAGState) -> DAGState:
        if state.get('skip_polisher', False):
            return {'polished_draft': state['draft']}

        prompt = f"请润色以下中文技术书稿，保持结构不变，提升清晰度与阅读质感：\n\n{state['draft']}"
        result = _complete(
            SYSTEM_PROMPT,
            prompt,
            model=settings.llm_model_for_role('reviewer'),
            role='reviewer',
            temperature=settings.llm_temperature_for_role('reviewer')
        )
        return {
            'polished_draft': result.content,
            'polisher_token_in': result.token_in,
            'polisher_token_out': result.token_out,
            'polisher_cost_usd': result.cost_usd
        }

    def style_controller(state: DAGState) -> DAGState:
        base = state.get('polished_draft') or state['draft']
        if not settings.enable_style_controller:
            return {'styled_draft': base}
        next_title = (state.get('next_lecture_title') or '').strip()
        next_focus = (state.get('next_lecture_focus') or '').strip()
        bridge_hint = ''
        if next_title:
            bridge_hint = f'结尾请自然过渡到下一小节《{next_title}》'
            if next_focus:
                bridge_hint += f'，并点明过渡原因（例如围绕“{next_focus[:80]}”展开）'
            bridge_hint += '。不要使用固定话术模板。'
        prompt = (
            '统一以下内容文风为中文出版级实战指南，避免翻译腔，保留 ##/### 层级与双语锚定；'
            f'{bridge_hint if bridge_hint else "若末段缺少衔接，请补一段自然过渡语句。"}\n\n'
            f'{base}'
        )
        result = _complete(
            SYSTEM_PROMPT,
            prompt,
            model=settings.llm_model_for_role('reviewer'),
            role='reviewer',
            temperature=settings.llm_temperature_for_role('reviewer')
        )
        return {
            'styled_draft': result.content,
            'style_token_in': result.token_in,
            'style_token_out': result.token_out,
            'style_cost_usd': result.cost_usd
        }

    def quality_inspector(state: DAGState) -> DAGState:
        candidate = state.get('styled_draft') or state.get('polished_draft') or state['draft']
        candidate = ensure_bridge_paragraph(
            candidate,
            next_lecture_title=state.get('next_lecture_title'),
            next_lecture_focus=state.get('next_lecture_focus')
        )
        quality = evaluate_markdown(candidate, expected_next_title=state.get('next_lecture_title'))
        return {
            'final_markdown': candidate,
            'quality_score': quality.score,
            'quality_issues': quality.issues,
            'passed': quality.passed,
            'needs_review': quality.needs_review
        }

    def formatter(state: DAGState) -> DAGState:
        prompt = (
            '请仅做 Markdown 规范化：统一标题层级、列表、代码块和段落间距，不改变语义。\n\n'
            f"{state['final_markdown']}"
        )
        result = _complete(
            SYSTEM_PROMPT,
            prompt,
            model=settings.llm_model_for_role('formatter'),
            role='formatter',
            temperature=settings.llm_temperature_for_role('formatter')
        )
        total_token_in = (
            state.get('parser_token_in', 0)
            + state.get('struct_token_in', 0)
            + state.get('writer_token_in', 0)
            + state.get('polisher_token_in', 0)
            + state.get('style_token_in', 0)
            + result.token_in
        )
        total_token_out = (
            state.get('parser_token_out', 0)
            + state.get('struct_token_out', 0)
            + state.get('writer_token_out', 0)
            + state.get('polisher_token_out', 0)
            + state.get('style_token_out', 0)
            + result.token_out
        )
        total_cost_usd = (
            state.get('parser_cost_usd', 0.0)
            + state.get('struct_cost_usd', 0.0)
            + state.get('writer_cost_usd', 0.0)
            + state.get('polisher_cost_usd', 0.0)
            + state.get('style_cost_usd', 0.0)
            + result.cost_usd
        )
        return {
            'final_markdown': strip_book_navigation(result.content),
            'formatter_token_in': result.token_in,
            'formatter_token_out': result.token_out,
            'formatter_cost_usd': result.cost_usd,
            'token_in': total_token_in,
            'token_out': total_token_out,
            'cost_usd': total_cost_usd
        }

    workflow.add_node('ChiefEditor', _timed(chief_editor))
    workflow.add_node('KnowledgeParser', _timed(knowledge_parser))
    workflow.add_node('ContextKeeper', _timed(context_keeper))
    workflow.add_node('StructDesigner', _timed(struct_designer))
    workflow.add_node('ContentWriter', _timed(content_writer))
    workflow.add_node('PreQuality', _timed(pre_quality))
    workflow.add_node('LanguagePolisher', _timed(language_polisher))
    # workflow.add_node('StyleController', _timed(style_controller))
    workflow.add_node('QualityInspector', _timed(quality_inspector))
    workflow.add_node('Formatter', _timed(formatter))

    workflow.add_edge(START, 'ChiefEditor')
    workflow.add_edge(START, 'KnowledgeParser')
    workflow.add_edge(START, 'ContextKeeper')
    workflow.add_edge('ChiefEditor', 'StructDesigner')
    workflow.add_edge('KnowledgeParser', 'StructDesigner')
    workflow.add_edge('ContextKeeper', 'StructDesigner')
    workflow.add_edge('StructDesigner', 'ContentWriter')
    workflow.add_edge('ContentWriter', 'PreQuality')
    workflow.add_edge('PreQuality', 'LanguagePolisher')
    # workflow.add_edge('PreQuality', 'StyleController')
    workflow.add_edge('LanguagePolisher', 'QualityInspector')
    # workflow.add_edge('StyleController', 'QualityInspector')
    workflow.add_edge('QualityInspector', 'Formatter')
    workflow.add_edge('Formatter', END)

    return workflow.compile()
