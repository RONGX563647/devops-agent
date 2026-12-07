import { memo, useRef, useState, type ReactNode } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';

function CodeBlock({ children }: { children?: ReactNode }) {
  const ref = useRef<HTMLPreElement | null>(null);
  const [copied, setCopied] = useState(false);

  async function copy() {
    const text = ref.current?.textContent ?? '';
    try {
      await navigator.clipboard?.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1200);
    } catch {
    }
  }

  return (
    <div className="code-wrap">
      <pre ref={ref}>{children}</pre>
      <button type="button" className="code-copy" onClick={() => void copy()} aria-label="复制代码">
        {copied ? '已复制' : '复制'}
      </button>
    </div>
  );
}

function Table({ children }: { children?: ReactNode }) {
  return (
    <div className="table-wrap">
      <table>{children}</table>
    </div>
  );
}

function Link({ href, children }: { href?: string; children?: ReactNode }) {
  const external = Boolean(href && /^https?:/i.test(href));
  return (
    <a href={href} {...(external ? { target: '_blank', rel: 'noreferrer noopener' } : {})}>
      {children}
    </a>
  );
}

const REMARK_PLUGINS = [remarkGfm];
const COMPONENTS = { pre: CodeBlock, table: Table, a: Link };

interface Props {
  content: string;
}

export const Markdown = memo(function Markdown({ content }: Props) {
  return (
    <div className="md">
      <ReactMarkdown remarkPlugins={REMARK_PLUGINS} components={COMPONENTS}>
        {content}
      </ReactMarkdown>
    </div>
  );
});
