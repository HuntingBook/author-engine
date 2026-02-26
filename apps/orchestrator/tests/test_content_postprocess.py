from __future__ import annotations

from app.content_postprocess import strip_book_navigation


def test_strip_book_navigation_removes_leading_nav_block() -> None:
    markdown = '''
## 全书导航图
- **第1章：系统边界**
  - 动态路由配置 (Configuring Dynamic Routes)

## 第1章：系统边界
### 动态路由配置 (Configuring Dynamic Routes)
正文内容
'''.strip()

    cleaned = strip_book_navigation(markdown)

    assert '## 全书导航图' not in cleaned
    assert cleaned.startswith('## 第1章：系统边界')
    assert '正文内容' in cleaned


def test_strip_book_navigation_keeps_normal_markdown_unchanged() -> None:
    markdown = '''
## 第1章：系统边界
### 动态路由配置 (Configuring Dynamic Routes)
正文内容
'''.strip()

    assert strip_book_navigation(markdown) == markdown


def test_strip_book_navigation_removes_autobreakpoint_marker() -> None:
    markdown = '''
## 第1章：系统边界
### 动态路由配置 (Configuring Dynamic Routes)
正文内容

>>（...本章未完，请回复“继续”加载下一小节...）<<
'''.strip()

    cleaned = strip_book_navigation(markdown)

    assert '本章未完' not in cleaned
    assert '请回复' not in cleaned
    assert cleaned.endswith('正文内容')


def test_strip_book_navigation_returns_empty_for_marker_only_text() -> None:
    markdown = '>>（...本章未完，请回复“继续”加载下一小节...）<<'
    assert strip_book_navigation(markdown) == ''
