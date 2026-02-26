from __future__ import annotations

import re


def strip_book_navigation(markdown: str) -> str:
    """Normalize lecture markdown for reader view and storage."""
    if not markdown:
        return markdown

    cleaned = re.sub(
        r'(?ims)^\s*##\s*全书导航图\s*\n.*?(?=^\s*##\s+|\Z)',
        '',
        markdown,
        count=1
    )
    # Remove auto-breakpoint hints that are for continuation protocol, not final reader content.
    cleaned = re.sub(
        r'>>?\s*（?\.\.\.本章未完[^<\n]*继续[^<\n]*）?\s*<<',
        '',
        cleaned,
        flags=re.IGNORECASE
    )
    cleaned = re.sub(
        r'(?im)^\s*（?\.\.\.本章未完[^。\n]*继续[^。\n]*）?\s*$',
        '',
        cleaned
    )
    cleaned = re.sub(r'\n{3,}', '\n\n', cleaned)
    cleaned = re.sub(r'^\s*\n+', '', cleaned, count=1)
    cleaned = cleaned.strip()

    # If content is only removable artifacts, return empty string instead of restoring dirty text.
    if markdown.strip() and not cleaned:
        if re.search(r'全书导航图|本章未完|请回复', markdown):
            return ''
        return markdown.strip()
    return cleaned
