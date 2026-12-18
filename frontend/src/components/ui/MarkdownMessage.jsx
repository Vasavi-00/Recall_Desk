import React, { useState } from "react";
import { Check, Copy } from "lucide-react";
import { DiagramRenderer } from "./DiagramRenderer";

function renderInline(text) {
  if (!text) return null;
  const tokens = [];
  const regex = /(`[^`]+`|\[[^\]]+\]\(https?:\/\/[^)\s]+\)|\*\*[^*]+\*\*|~~[^~]+~~|\*[^*]+\*)/g;
  let lastIndex = 0;
  let match;
  let key = 0;

  while ((match = regex.exec(text)) !== null) {
    if (match.index > lastIndex) {
      tokens.push(text.slice(lastIndex, match.index));
    }
    const token = match[0];
    if (token.startsWith("`") && token.endsWith("`")) {
      tokens.push(<code key={key++}>{token.slice(1, -1)}</code>);
    } else if (token.startsWith("[")) {
      const linkMatch = token.match(/^\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)$/);
      if (linkMatch) {
        tokens.push(
          <a
            key={key++}
            href={linkMatch[2]}
            target="_blank"
            rel="noopener noreferrer"
            style={{ color: "var(--accent)", textDecoration: "underline", fontWeight: 500 }}
          >
            {linkMatch[1]}
          </a>
        );
      } else {
        tokens.push(token);
      }
    } else if (token.startsWith("**") && token.endsWith("**")) {
      tokens.push(<strong key={key++}>{token.slice(2, -2)}</strong>);
    } else if (token.startsWith("~~") && token.endsWith("~~")) {
      tokens.push(<del key={key++}>{token.slice(2, -2)}</del>);
    } else if (token.startsWith("*") && token.endsWith("*")) {
      tokens.push(<em key={key++}>{token.slice(1, -1)}</em>);
    }
    lastIndex = regex.lastIndex;
  }
  if (lastIndex < text.length) {
    tokens.push(text.slice(lastIndex));
  }
  return tokens;
}

function isTableStart(lines, idx) {
  return (
    idx + 1 < lines.length &&
    lines[idx].includes("|") &&
    /^\s*\|?\s*:?-{2,}:?\s*\|/.test(lines[idx + 1])
  );
}

function CodeBlock({ language, code }) {
  const [copied, setCopied] = useState(false);

  function handleCopy() {
    if (navigator?.clipboard?.writeText) {
      navigator.clipboard.writeText(code).catch(() => {});
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    }
  }

  return (
    <div className="md-code-block">
      <div className="md-code-header">
        <span>{language || "code"}</span>
        <button type="button" className="md-copy-btn" onClick={handleCopy}>
          {copied ? <Check size={12} /> : <Copy size={12} />}
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
      <pre>
        <code>{code}</code>
      </pre>
    </div>
  );
}

function preprocessMarkdown(raw) {
  // Normalize line endings and restore tables that arrive collapsed onto a single line.
  const text = String(raw || "").replace(/\r\n/g, "\n");
  const lines = text.split("\n");
  const out = [];
  let inFence = false;

  for (const line of lines) {
    if (line.trim().startsWith("```")) {
      inFence = !inFence;
      out.push(line);
      continue;
    }
    if (!inFence && /\|\s*:?-{2,}:?\s*\|/.test(line) && /\|\s+\|/.test(line)) {
      const splitLines = line.replace(/\|\s+\|/g, "|\n|").split("\n");
      const sepIdx = splitLines.findIndex((l) => /^\s*\|(?:\s*:?-{2,}:?\s*\|)+\s*$/.test(l));
      if (sepIdx > 0) {
        const colCount = splitLines[sepIdx].trim().replace(/^\|/, "").replace(/\|$/, "").split("|").length;
        const headerLine = splitLines[sepIdx - 1];
        const firstPipe = headerLine.indexOf("|");
        if (firstPipe > 0) {
          const prefix = headerLine.slice(0, firstPipe).trim();
          const candidateHeader = headerLine.slice(firstPipe);
          const candidateCols = candidateHeader.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").length;
          if (prefix && candidateCols === colCount) {
            splitLines[sepIdx - 1] = `${prefix}\n\n${candidateHeader}`;
          }
        }
      }
      out.push(...splitLines);
      continue;
    }
    out.push(line);
  }

  return out.join("\n");
}

export function MarkdownMessage({ content }) {
  if (!content) return null;
  const lines = preprocessMarkdown(content).split("\n");
  const blocks = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];

    // Fenced code or Mermaid diagram block
    if (line.trim().startsWith("```")) {
      const lang = line.trim().slice(3).trim().toLowerCase();
      const codeLines = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith("```")) {
        codeLines.push(lines[i]);
        i += 1;
      }
      i += 1;
      const body = codeLines.join("\n");
      if (lang === "mermaid") {
        blocks.push(<DiagramRenderer key={`diag_${blocks.length}`} source={body} />);
      } else {
        blocks.push(<CodeBlock key={`code_${blocks.length}`} language={lang} code={body} />);
      }
      continue;
    }

    if (!line.trim()) {
      i += 1;
      continue;
    }

    if (/^\s*(?:---|\*\*\*|___)\s*$/.test(line)) {
      blocks.push(<hr key={`hr_${blocks.length}`} className="md-hr" />);
      i += 1;
      continue;
    }

    const hMatch = line.match(/^(#{1,4})\s+(.+)$/);
    if (hMatch) {
      const level = hMatch[1].length;
      const text = hMatch[2].trim();
      if (level === 1) blocks.push(<h3 key={`h_${blocks.length}`} className="md-h1">{renderInline(text)}</h3>);
      else if (level === 2) blocks.push(<h4 key={`h_${blocks.length}`} className="md-h2">{renderInline(text)}</h4>);
      else blocks.push(<h5 key={`h_${blocks.length}`} className="md-h3">{renderInline(text)}</h5>);
      i += 1;
      continue;
    }

    if (line.trim().startsWith("> ")) {
      const quoteLines = [];
      while (i < lines.length && lines[i].trim().startsWith("> ")) {
        quoteLines.push(lines[i].trim().slice(2));
        i += 1;
      }
      blocks.push(
        <blockquote key={`bq_${blocks.length}`} className="md-quote">
          {renderInline(quoteLines.join(" "))}
        </blockquote>
      );
      continue;
    }

    if (isTableStart(lines, i)) {
      const splitRow = (row) =>
        row.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
      const headers = splitRow(line);
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
        rows.push(splitRow(lines[i]));
        i += 1;
      }
      blocks.push(
        <div key={`tbl_${blocks.length}`} className="table-wrap" style={{ margin: "6px 0", border: "1px solid var(--border)", borderRadius: 8 }}>
          <table className="data-table">
            <thead>
              <tr>{headers.map((h, idx) => <th key={idx}>{renderInline(h)}</th>)}</tr>
            </thead>
            <tbody>
              {rows.map((r, rIdx) => (
                <tr key={rIdx}>{r.map((cell, cIdx) => <td key={cIdx}>{renderInline(cell)}</td>)}</tr>
              ))}
            </tbody>
          </table>
        </div>
      );
      continue;
    }

    // Unordered list (preserving nested indented items)
    if (/^\s*[-*]\s+/.test(line)) {
      const items = [];
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
        const indent = lines[i].match(/^(\s*)/)[1].length;
        const text = lines[i].replace(/^\s*[-*]\s+/, "");
        items.push({ text, nested: indent >= 2 });
        i += 1;
      }
      blocks.push(
        <ul key={`ul_${blocks.length}`} className="md-list">
          {items.map((it, idx) => (
            <li key={idx} className={it.nested ? "md-subitem" : undefined}>
              {renderInline(it.text)}
            </li>
          ))}
        </ul>
      );
      continue;
    }

    // Ordered list (supporting 1. / 1) markers, continued numbering after code blocks, and nested sub-items)
    const firstOrdered = line.match(/^\s*(\d+)[.)]\s+/);
    if (firstOrdered) {
      const startNum = parseInt(firstOrdered[1], 10) || 1;
      const steps = [];
      while (i < lines.length && (/^\s*\d+[.)]\s+/.test(lines[i]) || /^\s{2,}[-*]\s+/.test(lines[i]))) {
        if (/^\s*\d+[.)]\s+/.test(lines[i])) {
          steps.push({ text: lines[i].replace(/^\s*\d+[.)]\s+/, ""), sub: [] });
        } else if (steps.length > 0) {
          steps[steps.length - 1].sub.push(lines[i].replace(/^\s*[-*]\s+/, ""));
        }
        i += 1;
      }
      blocks.push(
        <ol key={`ol_${blocks.length}`} start={startNum} className="md-list">
          {steps.map((st, idx) => (
            <li key={idx}>
              {renderInline(st.text)}
              {st.sub.length > 0 && (
                <ul className="md-sublist">
                  {st.sub.map((s, sIdx) => (
                    <li key={sIdx}>{renderInline(s)}</li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ol>
      );
      continue;
    }

    const paraLines = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !lines[i].trim().startsWith("```") &&
      !/^\s*(?:---|\*\*\*|___)\s*$/.test(lines[i]) &&
      !/^(#{1,4})\s+/.test(lines[i]) &&
      !lines[i].trim().startsWith("> ") &&
      !isTableStart(lines, i) &&
      !/^\s*[-*]\s+/.test(lines[i]) &&
      !/^\s*\d+[.)]\s+/.test(lines[i])
    ) {
      paraLines.push(lines[i].trim());
      i += 1;
    }
    blocks.push(
      <p key={`p_${blocks.length}`} className="md-para">
        {renderInline(paraLines.join(" "))}
      </p>
    );
  }

  return <div className="markdown-body">{blocks}</div>;
}
