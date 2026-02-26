from __future__ import annotations

import re

SENSITIVE_PATTERNS = [
    r'(?i)udemy',
    r'(?i)youtube',
    r'(?i)coursera',
    r'(?i)instructor',
    r'讲师[：: ]?[^，。\n]*',
    r'(?i)in this video',
    r'(?i)in this lecture',
    r'(?i)as we saw in the video',
    r'(/[\w\-.]+)+',
    r'\b[\w\.-]+@[\w\.-]+\.\w+\b'
]


def sanitize_source_text(raw_text: str) -> str:
    sanitized = raw_text
    for pattern in SENSITIVE_PATTERNS:
        sanitized = re.sub(pattern, '[已脱敏]', sanitized)

    sanitized = re.sub(r'\n{3,}', '\n\n', sanitized)
    return sanitized.strip()
