from __future__ import annotations

from pathlib import Path

from app.scanner import _fallback_from_captions, _parse_markdown_course, _parse_markdown_structure, _pick_best_script


def test_parse_markdown_structure(tmp_path: Path) -> None:
    md = tmp_path / 'course.md'
    md.write_text(
        '## 第1章：起步\n\n### 环境准备 (Environment Setup)\n\n正文\n\n### API 设计 (API Design)\n',
        encoding='utf-8'
    )

    sections = _parse_markdown_structure(md)
    assert len(sections) == 1
    assert sections[0].title == '第1章：起步'
    assert len(sections[0].lectures) == 2


def test_fallback_from_captions(tmp_path: Path) -> None:
    captions = tmp_path / 'my-captions'
    captions.mkdir()
    (captions / '001_intro.txt').write_text('第一节：课程介绍', encoding='utf-8')
    (captions / '002_api.txt').write_text('第二节：API 入门', encoding='utf-8')

    sections = _fallback_from_captions(tmp_path)
    assert len(sections) == 1
    assert len(sections[0].lectures) == 2
    assert sections[0].lectures[0].order_no == 1


def test_parse_markdown_course_supports_h1_h2_outline_and_overview(tmp_path: Path) -> None:
    md = tmp_path / 'course.md'
    md.write_text(
        '# 系统化学习路线\n'
        '\n'
        '本课程将从工程化视角讲解完整工作流。\n'
        '你将学会如何把零散素材整理成结构化资产。\n'
        '\n'
        '## 模块一：基础框架\n'
        '### 项目初始化\n'
        '### 目录约定\n'
        '## 模块二：内容生产\n'
        '### 生成流程\n',
        encoding='utf-8'
    )

    result = _parse_markdown_course(md)
    assert len(result.sections) == 2
    assert result.sections[0].title == '模块一：基础框架'
    assert result.sections[0].lectures[0].title == '项目初始化'
    assert result.overview_markdown is not None
    assert '工程化视角' in result.overview_markdown


def test_parse_markdown_course_uses_udemy_directory_zone(tmp_path: Path) -> None:
    md = tmp_path / 'course.md'
    md.write_text(
        '# The Ultimate React Course\n'
        '\n'
        '### 课程描述\n'
        '这是一门面向实战的 React 全栈课程。\n'
        '你会从基础走到工程化交付。\n'
        '\n'
        '## 📑 目录\n'
        '### React Fundamentals\n'
        '- Why React\n'
        '- JSX Essentials\n'
        '### Next.js Core\n'
        '- App Router Basics\n'
        '- Data Fetching Patterns\n'
        '\n'
        '## 📝 完整字幕内容\n'
        '### React Fundamentals\n'
        '这里开始是完整字幕正文，不应当参与目录提取。\n',
        encoding='utf-8'
    )

    result = _parse_markdown_course(md)
    assert len(result.sections) == 2
    assert result.sections[0].title == 'React Fundamentals'
    assert [lecture.title for lecture in result.sections[0].lectures] == ['Why React', 'JSX Essentials']
    assert [lecture.title for lecture in result.sections[1].lectures] == ['App Router Basics', 'Data Fetching Patterns']
    assert result.overview_markdown is not None
    assert '面向实战' in result.overview_markdown
    assert result.sections[0].lectures[0].order_no == 1
    assert result.sections[1].lectures[0].order_no == 3


def test_outline_lecture_order_uses_bullet_numbering_when_present(tmp_path: Path) -> None:
    md = tmp_path / 'course.md'
    md.write_text(
        '### 课程描述\n'
        '描述内容\n'
        '## 📑 目录\n'
        '### Section A\n'
        '- 101 Intro\n'
        '- 102 Setup\n'
        '### Section B\n'
        '- 103 Components\n'
        '## 📝 完整字幕内容\n',
        encoding='utf-8'
    )

    result = _parse_markdown_course(md)
    assert len(result.sections) == 2
    assert result.sections[0].lectures[0].order_no == 101
    assert result.sections[0].lectures[1].order_no == 102
    assert result.sections[1].lectures[0].order_no == 103


def test_parse_markdown_course_overview_stops_at_horizontal_rule_and_not_truncated(tmp_path: Path) -> None:
    md = tmp_path / 'course.md'
    long_tail = 'A' * 2800
    md.write_text(
        '### 课程描述\n'
        '第一段简介\n'
        '\n'
        f'{long_tail}\n'
        '\n'
        '---\n'
        '这段不应进入课程简介\n'
        '\n'
        '## 📑 目录\n'
        '### Section A\n'
        '- Intro\n'
        '## 📝 完整字幕内容\n',
        encoding='utf-8'
    )

    result = _parse_markdown_course(md)
    assert result.overview_markdown is not None
    assert long_tail in result.overview_markdown
    assert '这段不应进入课程简介' not in result.overview_markdown
    assert '---' not in result.overview_markdown


def test_pick_best_script_supports_nested_captions_markdown(tmp_path: Path) -> None:
    course_dir = tmp_path / 'The Ultimate React Course 2025_ React, Next.js, Redux & More'
    captions_dir = course_dir / 'The Ultimate React Course 2025_ React, Next.js, Redux & More_captions'
    captions_dir.mkdir(parents=True)
    nested_md = captions_dir / 'The Ultimate React Course 2025_ React, Next.js, Redux & More_完整字幕.md'
    nested_md.write_text('## 📑 目录\n### A\n- B\n## 📝 完整字幕内容\n', encoding='utf-8')

    picked = _pick_best_script(course_dir, course_dir.name)
    assert picked is not None
    assert picked == nested_md
