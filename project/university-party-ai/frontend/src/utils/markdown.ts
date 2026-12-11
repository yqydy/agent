import MarkdownIt from 'markdown-it';
import DOMPurify from 'dompurify';

const md = new MarkdownIt({
  html: false,
  linkify: true,
  breaks: true,
});

export function renderMarkdown(text: string): string {
  if (!text) return '';
  const rawHtml = md.render(text);
  const sanitized = DOMPurify.sanitize(rawHtml, {
    ALLOWED_TAGS: [
      'p', 'br', 'strong', 'em', 'code', 'pre', 'blockquote',
      'ul', 'ol', 'li', 'h1', 'h2', 'h3', 'h4', 'h5',
      'table', 'thead', 'tbody', 'tr', 'th', 'td', 'a', 'hr', 'span',
    ],
    ALLOWED_ATTR: ['href', 'target', 'rel', 'class', 'data-ref-index'],
  });
  return sanitized.replace(
    /【资料(\d+)】/g,
    '<button type="button" class="cite-pill" data-ref-index="$1">资料$1</button>',
  );
}
