from __future__ import annotations

from app.quality import evaluate_markdown


def test_quality_passes_for_valid_markdown() -> None:
    markdown = '''
## 第1章：系统边界

### 动态路由配置 (Configuring Dynamic Routes)

我们先定义边界，再定义能力。接下来，我们将进入策略编排层。
'''
    result = evaluate_markdown(markdown)
    assert result.passed is True
    assert result.score >= 0.7


def test_quality_rejects_forbidden_terms() -> None:
    markdown = '''
## 第1章：系统边界
### Lecture 5 (Routing)
在本视频中，讲师说我们这样做。
'''
    result = evaluate_markdown(markdown)
    assert result.passed is False
    assert any('禁用词' in issue for issue in result.issues)


def test_quality_rejects_global_navigation_in_lecture() -> None:
    markdown = '''
## 全书导航图
- **第1章：系统边界**
  - 动态路由配置 (Configuring Dynamic Routes)

## 第1章：系统边界
### 动态路由配置 (Configuring Dynamic Routes)
至此，我们完成基础搭建。接下来进入 API 交互。
'''
    result = evaluate_markdown(markdown)
    assert result.passed is False
    assert any('全书导航图' in issue for issue in result.issues)


def test_quality_rejects_autobreakpoint_marker() -> None:
    markdown = '''
## 第1章：系统边界
### 动态路由配置 (Configuring Dynamic Routes)
至此，我们完成基础搭建。接下来进入 API 交互。
>>（...本章未完，请回复“继续”加载下一小节...）<<
'''
    result = evaluate_markdown(markdown)
    assert result.passed is False
    assert any('本章未完' in issue for issue in result.issues)
