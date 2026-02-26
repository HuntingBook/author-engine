from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class QualityIssueHint:
    issue: str
    snippet: str | None
    locatable: bool


@dataclass
class QualityResult:
    passed: bool
    score: float
    issues: list[str]
    hints: list[QualityIssueHint]
    needs_review: bool


BANNED_TERMS = ['讲师说', '在本视频中', 'Ghostwriter Note']

BRIDGE_NATURAL_PATTERNS = [
    r'在此基础上',
    r'由此',
    r'顺着这一(脉络|思路)',
    r'为.*奠定.*基础',
    r'为了把.*落到',
    r'围绕.*(展开|深入)',
    r'下一(小节|节|部分|章)'
]


def _extract_tail_paragraph(markdown: str) -> str:
    if not markdown:
        return ''
    text = re.sub(r'```[\s\S]*?```', '\n', markdown)
    lines = [line.strip() for line in text.splitlines()]
    lines = [line for line in lines if line and not line.startswith('#') and not line.startswith('- ') and not line.startswith('* ')]
    if not lines:
        return ''
    return '\n'.join(lines[-6:])


def _has_bridge_paragraph(markdown: str, expected_next_title: str | None = None) -> bool:
    tail = _extract_tail_paragraph(markdown)
    if not tail:
        return False
    if expected_next_title and expected_next_title.strip():
        normalized_title = re.sub(r'\s+', ' ', expected_next_title.strip())
        if normalized_title and normalized_title in tail:
            return True
    return any(re.search(pattern, tail) for pattern in BRIDGE_NATURAL_PATTERNS)


def _requires_bridge(expected_next_title: str | None = None) -> bool:
    return bool((expected_next_title or '').strip())


def ensure_bridge_paragraph(
    markdown: str,
    next_lecture_title: str | None = None,
    next_lecture_focus: str | None = None
) -> str:
    text = (markdown or '').rstrip()
    if not text:
        return text
    if not _requires_bridge(next_lecture_title):
        return text
    if _has_bridge_paragraph(text, expected_next_title=next_lecture_title):
        return text

    focus = (next_lecture_focus or '').strip()
    if len(focus) > 80:
        focus = f'{focus[:80]}...'
    next_title = (next_lecture_title or '').strip()
    if focus:
        bridge = (
            f'在此基础上，下一小节《{next_title}》将围绕“{focus}”继续推进，'
            '把本节形成的方法落到更具体的实现层。'
        )
    else:
        bridge = (
            f'在此基础上，下一小节《{next_title}》会继续把这条实现主线向前推进。'
        )
    return f'{text}\n\n{bridge}'


def evaluate_markdown(markdown: str, expected_next_title: str | None = None) -> QualityResult:
    issues: list[str] = []
    hints: list[QualityIssueHint] = []
    lines = (markdown or '').splitlines()

    def add_issue(issue: str, snippet: str | None = None, locatable: bool = True) -> None:
        issues.append(issue)
        hints.append(
            QualityIssueHint(
                issue=issue,
                snippet=snippet.strip() if isinstance(snippet, str) and snippet.strip() else None,
                locatable=locatable and bool(snippet and snippet.strip())
            )
        )

    if '## ' not in markdown or '### ' not in markdown:
        fallback = next((line.strip() for line in lines if line.strip()), None)
        add_issue('缺少必须的 ## / ### 标题层级。', fallback, locatable=bool(fallback))

    lecture_number_pattern = re.compile(r'###\s*(Lecture|\d+\.\d+|\d+\s*[\-:])', flags=re.IGNORECASE)
    lecture_number_match = lecture_number_pattern.search(markdown)
    if lecture_number_match:
        add_issue('小节标题存在违禁编号格式。', lecture_number_match.group(0))

    # section_headers = re.findall(r'^###\s+(.+)$', markdown, flags=re.MULTILINE)
    # for header in section_headers:
    #     if '(' not in header or ')' not in header:
    #         add_issue('小节标题未满足双语锚定格式（中文 + 英文）。', f'### {header}')
    #         break

    if _requires_bridge(expected_next_title) and not _has_bridge_paragraph(
        markdown,
        expected_next_title=expected_next_title
    ):
        tail = _extract_tail_paragraph(markdown)
        snippet = tail.splitlines()[-1] if tail else next((line.strip() for line in reversed(lines) if line.strip()), None)
        add_issue('缺少章节桥接语句。', snippet, locatable=bool(snippet))

    for term in BANNED_TERMS:
        if term in markdown:
            add_issue(f'命中禁用词：{term}', term)

    nav_match = re.search(r'^\s*##\s*全书导航图\s*$', markdown, flags=re.MULTILINE)
    if nav_match:
        add_issue('小节正文不应包含“全书导航图”。', nav_match.group(0))

    if '本章未完' in markdown and '继续' in markdown:
        continuation_match = re.search(r'>>（?[^>\n]*本章未完[^>\n]*继续[^>\n]*<<', markdown)
        add_issue(
            '小节正文不应包含“本章未完，请回复继续”续写提示。',
            continuation_match.group(0) if continuation_match else '本章未完，请回复“继续”加载下一小节'
        )

    score = max(0.0, 1 - len(issues) * 0.12)
    critical_keywords = ('违禁', '全书导航图', '本章未完', '双语锚定', '标题层级')
    passed = score >= 0.7 and not any(any(keyword in issue for keyword in critical_keywords) for issue in issues)
    needs_review = not passed and len(issues) > 0

    return QualityResult(
        passed=passed,
        score=round(score, 3),
        issues=issues,
        hints=hints,
        needs_review=needs_review
    )
