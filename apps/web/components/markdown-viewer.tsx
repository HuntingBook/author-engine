'use client';

import { CSSProperties, useEffect, useMemo, useRef } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

function clearReviewMarks(root: HTMLElement) {
  const marks = root.querySelectorAll('mark.md-review-mark[data-review-mark="1"]');
  marks.forEach((mark) => {
    const parent = mark.parentNode;
    if (!parent) {
      return;
    }
    parent.replaceChild(document.createTextNode(mark.textContent || ''), mark);
    parent.normalize();
  });
}

function canHighlightTextNode(node: Text): boolean {
  const parent = node.parentElement;
  if (!parent) {
    return false;
  }
  if (parent.closest('pre, code')) {
    return false;
  }
  return Boolean(node.data && node.data.trim());
}

function highlightPhrase(root: HTMLElement, phrase: string, maxMatches: number): number {
  if (!phrase) {
    return 0;
  }
  const needle = phrase.toLowerCase();
  const encodedKey = encodeURIComponent(needle);
  let matches = 0;

  const walker = document.createTreeWalker(
    root,
    NodeFilter.SHOW_TEXT,
    {
      acceptNode(node) {
        return canHighlightTextNode(node as Text) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
      }
    }
  );

  const textNodes: Text[] = [];
  while (walker.nextNode()) {
    textNodes.push(walker.currentNode as Text);
  }

  for (const node of textNodes) {
    if (matches >= maxMatches) {
      break;
    }
    let currentNode: Text | null = node;
    while (currentNode && matches < maxMatches) {
      const index = currentNode.data.toLowerCase().indexOf(needle);
      if (index < 0) {
        break;
      }

      const matched = currentNode.splitText(index);
      currentNode = matched.splitText(phrase.length);
      const mark = document.createElement('mark');
      mark.className = 'md-review-mark';
      mark.dataset.reviewMark = '1';
      mark.dataset.reviewKey = encodedKey;
      mark.textContent = matched.data;
      matched.parentNode?.replaceChild(mark, matched);
      matches += 1;
    }
  }

  return matches;
}

export function MarkdownViewer({
  content,
  highlights = [],
  fontScale = 1,
  className,
  ariaLabel = '章节正文'
}: {
  content: string;
  highlights?: string[];
  fontScale?: number;
  className?: string;
  ariaLabel?: string;
}) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const composedClassName = className ? `reader-markdown ${className}` : 'reader-markdown';
  const normalizedContent = useMemo(() => String(content || ''), [content]);
  const containerStyle = useMemo(
    () =>
      ({
        '--reader-font-scale': String(fontScale)
      }) as CSSProperties,
    [fontScale]
  );

  const normalizedHighlights = useMemo(
    () =>
      Array.from(new Set((highlights || []).map((item) => item.trim()).filter((item) => item.length > 1)))
        .sort((a, b) => b.length - a.length)
        .slice(0, 20),
    [highlights]
  );

  useEffect(() => {
    const root = containerRef.current;
    if (!root) {
      return;
    }
    clearReviewMarks(root);
    if (!normalizedHighlights.length) {
      return;
    }
    for (const phrase of normalizedHighlights) {
      highlightPhrase(root, phrase, 6);
    }
  }, [normalizedContent, normalizedHighlights]);

  return (
    <div ref={containerRef} className={composedClassName} aria-label={ariaLabel} style={containerStyle}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
      >
        {normalizedContent}
      </ReactMarkdown>
    </div>
  );
}
