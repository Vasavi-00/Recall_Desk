import React, { useMemo, useState } from "react";
import { Check, Code2, Copy, GitBranch } from "lucide-react";

function cleanLabel(raw) {
  return String(raw || "")
    .trim()
    .replace(/^["'`]+|["'`]+$/g, "")
    .replace(/\*\*(.*?)\*\*/g, "$1")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/<br\s*\/?>/gi, " ")
    .replace(/<[^>]+>/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

function wrapText(text, maxChars = 22, maxLines = 3) {
  const words = cleanLabel(text).split(/\s+/).filter(Boolean);
  if (words.length === 0) return [""];
  const lines = [];
  let cur = words[0];
  for (let i = 1; i < words.length; i++) {
    if ((cur + " " + words[i]).length <= maxChars) {
      cur += " " + words[i];
    } else {
      lines.push(cur);
      cur = words[i];
      if (lines.length >= maxLines - 1) {
        const rest = words.slice(i + 1).join(" ");
        if (rest) {
          const combined = cur + " " + rest;
          cur = combined.length > maxChars ? combined.slice(0, maxChars - 1) + "…" : combined;
        }
        break;
      }
    }
  }
  lines.push(cur);
  return lines.slice(0, maxLines);
}

/**
 * Split a flowchart line into node expressions and edge metadata while ignoring arrows inside quotes/brackets.
 */
function splitFlowchartChain(line) {
  const parts = [];
  const edges = [];
  let i = 0;
  let tokenStart = 0;
  let quoteChar = null;
  let bracketDepth = 0;

  const isBoundaryAt = (pos) => {
    const rest = line.slice(pos);
    // Match: -- label --> | -->|label| | -. label .-> | -.->|label| | == label ==> | ==>|label| | --> | -.-> | ==>
    return rest.match(
      /^(?:--+\s*\|([^|]+)\|\s*-->|--+\s+([^->|][^->]*?)\s+-->|-->\s*\|([^|]+)\||-\.\s*([^.|]+?)\s*\.->|-\.->\s*\|([^|]+)\||==+\s*([^=>|]+?)\s*==>|==>\s*\|([^|]+)\||-->|-\.->|==>)/
    );
  };

  while (i < line.length) {
    const ch = line[i];
    if (quoteChar) {
      if (ch === quoteChar && line[i - 1] !== "\\") quoteChar = null;
      i += 1;
      continue;
    }
    if (ch === '"' || ch === "'") {
      quoteChar = ch;
      i += 1;
      continue;
    }
    if (ch === "[" || ch === "{" || ch === "(") {
      bracketDepth += 1;
      i += 1;
      continue;
    }
    if (ch === "]" || ch === "}" || ch === ")") {
      bracketDepth = Math.max(0, bracketDepth - 1);
      i += 1;
      continue;
    }

    if (bracketDepth === 0) {
      const m = isBoundaryAt(i);
      if (m) {
        parts.push(line.slice(tokenStart, i).trim());
        const rawLabel = m[1] || m[2] || m[3] || m[4] || m[5] || m[6] || m[7] || "";
        edges.push({
          label: cleanLabel(rawLabel),
          dashed: m[0].includes("-."),
        });
        i += m[0].length;
        tokenStart = i;
        continue;
      }
    }
    i += 1;
  }

  parts.push(line.slice(tokenStart).trim());
  return { parts, edges };
}

function parseNodeToken(token, nodesMap) {
  const trimmed = token.trim().replace(/;$/, "");
  if (!trimmed) return null;

  const patterns = [
    { re: /^([A-Za-z0-9_-]+)\s*\(\((.+)\)\)$/, shape: "circle" },
    { re: /^([A-Za-z0-9_-]+)\s*\{\{(.+)\}\}$/, shape: "diamond" },
    { re: /^([A-Za-z0-9_-]+)\s*\{(.+)\}$/, shape: "diamond" },
    { re: /^([A-Za-z0-9_-]+)\s*\(\[(.+)\]\)$/, shape: "round" },
    { re: /^([A-Za-z0-9_-]+)\s*\((.+)\)$/, shape: "round" },
    { re: /^([A-Za-z0-9_-]+)\s*\[(.+)\]$/, shape: "rect" },
    { re: /^([A-Za-z0-9_-]+)$/, shape: null },
  ];

  for (const { re, shape } of patterns) {
    const m = trimmed.match(re);
    if (m) {
      const id = m[1];
      const label = m[2] !== undefined ? cleanLabel(m[2]) : null;
      if (!nodesMap.has(id)) {
        nodesMap.set(id, { id, label: label || id, shape: shape || "rect" });
      } else {
        const existing = nodesMap.get(id);
        if (label) existing.label = label;
        if (shape) existing.shape = shape;
      }
      return id;
    }
  }
  return null;
}

function classifyNodeTone(label, shape, idx) {
  if (shape === "diamond") return "decision";
  if (idx === 0) return "start";
  const low = cleanLabel(label).toLowerCase();
  if (/\b(error|fail|failed|invalid|reject|rejected|block|blocked|denied|401|403|500)\b/.test(low)) {
    return "error";
  }
  if (/\b(success|succeed|issued|valid|verified|resolved|complete|completed|200 ok|allow|allowed)\b/.test(low)) {
    return "success";
  }
  return "default";
}

function parseFlowchart(lines) {
  const header = lines[0].trim();
  let isLR = /\b(LR|RL)\b/i.test(header);
  const nodesMap = new Map();
  const edges = [];

  for (let i = 1; i < lines.length; i++) {
    const line = lines[i].trim();
    if (!line || line.startsWith("%%")) continue;
    if (/^direction\s+(LR|RL)\b/i.test(line)) {
      isLR = true;
      continue;
    }
    if (/^direction\s+(TD|TB|BT)\b/i.test(line)) {
      isLR = false;
      continue;
    }
    if (/^(subgraph|end|classDef|class|style|linkStyle|click)\b/i.test(line)) {
      continue;
    }

    const chain = splitFlowchartChain(line);
    if (chain.edges.length > 0) {
      for (let j = 0; j < chain.parts.length - 1; j++) {
        const fromId = parseNodeToken(chain.parts[j], nodesMap);
        const toId = parseNodeToken(chain.parts[j + 1], nodesMap);
        if (fromId && toId) {
          edges.push({
            from: fromId,
            to: toId,
            label: chain.edges[j].label,
            dashed: chain.edges[j].dashed,
          });
        }
      }
    } else {
      parseNodeToken(line, nodesMap);
    }
  }

  const nodes = Array.from(nodesMap.values());
  if (nodes.length === 0) return null;

  // Assign topological layers safely while ignoring back-edges for level assignment
  const adj = new Map(nodes.map((n) => [n.id, []]));
  const inDegree = new Map(nodes.map((n) => [n.id, 0]));
  for (const e of edges) {
    if (e.from !== e.to) {
      adj.get(e.from)?.push(e.to);
      inDegree.set(e.to, (inDegree.get(e.to) || 0) + 1);
    }
  }

  const level = new Map(nodes.map((n) => [n.id, 0]));
  const queue = nodes.filter((n) => (inDegree.get(n.id) || 0) === 0).map((n) => n.id);
  if (queue.length === 0) queue.push(nodes[0].id);

  const visitedSteps = new Map();
  while (queue.length > 0) {
    const cur = queue.shift();
    const steps = (visitedSteps.get(cur) || 0) + 1;
    if (steps > nodes.length + 2) continue;
    visitedSteps.set(cur, steps);
    for (const nxt of adj.get(cur) || []) {
      const nextLvl = (level.get(cur) || 0) + 1;
      if (nextLvl > (level.get(nxt) || 0) && nextLvl <= nodes.length) {
        level.set(nxt, nextLvl);
        queue.push(nxt);
      }
    }
  }

  const layers = new Map();
  for (const n of nodes) {
    const lv = level.get(n.id) || 0;
    if (!layers.has(lv)) layers.set(lv, []);
    layers.get(lv).push(n);
  }
  const sortedLayerKeys = Array.from(layers.keys()).sort((a, b) => a - b);

  const nodeW = 192;
  const nodeH = 66;
  const gapX = isLR ? 76 : 44;
  const gapY = isLR ? 34 : 62;
  const pad = 34;

  const maxPerLayer = Math.max(1, ...Array.from(layers.values()).map((arr) => arr.length));
  const positions = new Map();

  let svgW;
  let svgH;

  if (isLR) {
    svgW = pad * 2 + sortedLayerKeys.length * nodeW + Math.max(0, sortedLayerKeys.length - 1) * gapX;
    svgH = pad * 2 + maxPerLayer * nodeH + Math.max(0, maxPerLayer - 1) * gapY;
    sortedLayerKeys.forEach((lk, colIdx) => {
      const group = layers.get(lk);
      const groupH = group.length * nodeH + (group.length - 1) * gapY;
      const startY = (svgH - groupH) / 2;
      group.forEach((n, rowIdx) => {
        positions.set(n.id, {
          x: pad + colIdx * (nodeW + gapX),
          y: startY + rowIdx * (nodeH + gapY),
          w: nodeW,
          h: nodeH,
          layer: lk,
        });
      });
    });
  } else {
    svgW = pad * 2 + maxPerLayer * nodeW + Math.max(0, maxPerLayer - 1) * gapX;
    svgH = pad * 2 + sortedLayerKeys.length * nodeH + Math.max(0, sortedLayerKeys.length - 1) * gapY;
    sortedLayerKeys.forEach((lk, rowIdx) => {
      const group = layers.get(lk);
      const groupW = group.length * nodeW + (group.length - 1) * gapX;
      const startX = (svgW - groupW) / 2;
      group.forEach((n, colIdx) => {
        positions.set(n.id, {
          x: startX + colIdx * (nodeW + gapX),
          y: pad + rowIdx * (nodeH + gapY),
          w: nodeW,
          h: nodeH,
          layer: lk,
        });
      });
    });
  }

  return { kind: "flowchart", isLR, nodes, edges, positions, svgW: Math.max(360, svgW), svgH: Math.max(180, svgH) };
}

function parseSequence(lines) {
  const participants = [];
  const pSet = new Map();
  const messages = [];

  const ensureP = (id, label) => {
    const cleanId = id.trim();
    if (!pSet.has(cleanId)) {
      const item = { id: cleanId, label: cleanLabel(label || cleanId) };
      pSet.set(cleanId, item);
      participants.push(item);
    } else if (label) {
      pSet.get(cleanId).label = cleanLabel(label);
    }
    return cleanId;
  };

  for (let i = 1; i < lines.length; i++) {
    const line = lines[i].trim();
    if (!line || line.startsWith("%%") || /^(autonumber|alt|else|opt|loop|end|Note)\b/i.test(line)) {
      continue;
    }
    const pMatch = line.match(/^(?:participant|actor)\s+([A-Za-z0-9_-]+)(?:\s+as\s+(.+))?$/i);
    if (pMatch) {
      ensureP(pMatch[1], pMatch[2]);
      continue;
    }
    const mMatch = line.match(/^([A-Za-z0-9_][A-Za-z0-9_-]*?)\s*(-->>|->>|-->|->|--x|-x)\s*([A-Za-z0-9_][A-Za-z0-9_-]*?)\s*:\s*(.+)$/);
    if (mMatch) {
      const from = ensureP(mMatch[1]);
      const dashed = mMatch[2].startsWith("--");
      const to = ensureP(mMatch[3]);
      const text = cleanLabel(mMatch[4]);
      messages.push({ from, to, dashed, text });
    }
  }

  if (participants.length === 0 || messages.length === 0) return null;

  // Compute column width from longest message/participant label so labels never collide
  const maxMsgLen = Math.max(18, ...messages.map((m) => m.text.length));
  const colW = Math.min(260, Math.max(175, maxMsgLen * 6.2 + 40));
  const pad = 42;
  const rowH = 56;
  const headerH = 44;
  const boxW = 132;
  const svgW = Math.max(400, pad * 2 + (participants.length - 1) * colW + boxW);
  const svgH = pad * 2 + headerH + messages.length * rowH + 26;
  const xMap = new Map();
  participants.forEach((p, idx) => {
    xMap.set(p.id, pad + boxW / 2 + idx * colW);
  });
  return { kind: "sequence", participants, messages, xMap, boxW, svgW, svgH, pad, headerH, rowH };
}

function FlowchartSVG({ model }) {
  const { isLR, nodes, edges, positions, svgW, svgH } = model;

  const tonePalette = {
    start: { fill: "#141726", stroke: "#141726", text: "#FFFFFF" },
    decision: { fill: "#EEEBFF", stroke: "#6658E8", text: "#171923" },
    success: { fill: "#EAF8F3", stroke: "#159B72", text: "#105E46" },
    error: { fill: "#FDEEEF", stroke: "#DC5B64", text: "#8C262E" },
    default: { fill: "#FFFFFF", stroke: "#D6D8E5", text: "#171923" },
  };

  return (
    <svg
      viewBox={`0 0 ${svgW} ${svgH}`}
      style={{ width: "100%", minWidth: Math.min(svgW, 460), height: "auto", maxHeight: 540, display: "block" }}
    >
      <defs>
        <marker id="rd-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
          <path d="M 0 1 L 10 5 L 0 9 z" fill="#6F778A" />
        </marker>
        <filter id="rd-node-shadow" x="-8%" y="-8%" width="116%" height="120%">
          <feDropShadow dx="0" dy="2" stdDeviation="2.5" floodColor="#141726" floodOpacity="0.06" />
        </filter>
      </defs>

      {edges.map((e, idx) => {
        const a = positions.get(e.from);
        const b = positions.get(e.to);
        if (!a || !b) return null;

        let x1, y1, x2, y2, d, lx, ly;
        const isBackward = b.layer < a.layer || e.from === e.to;

        if (isBackward) {
          // Route loop/back edges cleanly around the outer margin
          if (isLR) {
            x1 = a.x + a.w / 2;
            y1 = a.y;
            x2 = b.x + b.w / 2;
            y2 = b.y;
            const arcY = Math.min(y1, y2) - 34;
            d = `M ${x1} ${y1} C ${x1} ${arcY}, ${x2} ${arcY}, ${x2} ${y2}`;
            lx = (x1 + x2) / 2;
            ly = arcY + 12;
          } else {
            x1 = a.x + a.w;
            y1 = a.y + a.h / 2;
            x2 = b.x + b.w;
            y2 = b.y + b.h / 2;
            const arcX = Math.max(x1, x2) + 46;
            d = `M ${x1} ${y1} C ${arcX} ${y1}, ${arcX} ${y2}, ${x2} ${y2}`;
            lx = arcX - 10;
            ly = (y1 + y2) / 2;
          }
        } else if (isLR) {
          x1 = a.x + a.w;
          y1 = a.y + a.h / 2;
          x2 = b.x;
          y2 = b.y + b.h / 2;
          const mx = (x1 + x2) / 2;
          d = `M ${x1} ${y1} C ${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}`;
          lx = mx;
          ly = (y1 + y2) / 2 - (y1 === y2 ? 0 : (idx % 2 === 0 ? 4 : -4));
        } else {
          x1 = a.x + a.w / 2;
          y1 = a.y + a.h;
          x2 = b.x + b.w / 2;
          y2 = b.y;
          const my = (y1 + y2) / 2;
          d = `M ${x1} ${y1} C ${x1} ${my}, ${x2} ${my}, ${x2} ${y2}`;
          lx = (x1 + x2) / 2;
          ly = my;
        }

        const pillLabel = e.label.length > 22 ? e.label.slice(0, 21) + "…" : e.label;
        const pillW = Math.min(138, pillLabel.length * 6.8 + 18);

        return (
          <g key={`edge_${idx}`}>
            <path
              d={d}
              fill="none"
              stroke={isBackward ? "#6658E8" : "#8E96A7"}
              strokeWidth="1.75"
              strokeDasharray={e.dashed || isBackward ? "5 4" : undefined}
              markerEnd="url(#rd-arrow)"
            />
            {pillLabel && (
              <g>
                <rect
                  x={lx - pillW / 2}
                  y={ly - 10}
                  width={pillW}
                  height={20}
                  rx="999"
                  fill="#EEEBFF"
                  stroke="#DAD4FC"
                />
                <text x={lx} y={ly + 3.5} textAnchor="middle" fontSize="10.2" fontWeight="600" fill="#5143D9">
                  {pillLabel}
                </text>
              </g>
            )}
          </g>
        );
      })}

      {nodes.map((n, idx) => {
        const pos = positions.get(n.id);
        if (!pos) return null;
        const tone = classifyNodeTone(n.label, n.shape, idx);
        const palette = tonePalette[tone];
        const isDecision = n.shape === "diamond";
        const lines = wrapText(n.label, isDecision ? 17 : 23, isDecision ? 2 : 3);
        const cx = pos.x + pos.w / 2;
        const cy = pos.y + pos.h / 2;

        return (
          <g key={n.id} filter="url(#rd-node-shadow)">
            {isDecision ? (
              <polygon
                points={`${cx},${pos.y - 10} ${pos.x + pos.w + 14},${cy} ${cx},${pos.y + pos.h + 10} ${pos.x - 14},${cy}`}
                fill={palette.fill}
                stroke={palette.stroke}
                strokeWidth="1.7"
              />
            ) : (
              <rect
                x={pos.x}
                y={pos.y}
                width={pos.w}
                height={pos.h}
                rx={n.shape === "round" || n.shape === "circle" ? 26 : 11}
                fill={palette.fill}
                stroke={palette.stroke}
                strokeWidth="1.6"
              />
            )}
            <text
              x={cx}
              y={cy - ((lines.length - 1) * 6.5) + 4}
              textAnchor="middle"
              fontSize="11.5"
              fontWeight="600"
              fill={palette.text}
            >
              {lines.map((ln, lIdx) => (
                <tspan key={lIdx} x={cx} dy={lIdx === 0 ? 0 : 13.5}>
                  {ln}
                </tspan>
              ))}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

function SequenceSVG({ model }) {
  const { participants, messages, xMap, boxW, svgW, svgH, pad, headerH, rowH } = model;
  const lineTop = pad + headerH;
  const lineBottom = svgH - pad;
  return (
    <svg
      viewBox={`0 0 ${svgW} ${svgH}`}
      style={{ width: "100%", minWidth: Math.min(svgW, 480), height: "auto", maxHeight: 540, display: "block" }}
    >
      <defs>
        <marker id="rd-seq-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
          <path d="M 0 1 L 10 5 L 0 9 z" fill="#6658E8" />
        </marker>
      </defs>

      {participants.map((p) => {
        const x = xMap.get(p.id);
        const label = p.label.length > 18 ? p.label.slice(0, 17) + "…" : p.label;
        return (
          <g key={p.id}>
            <line x1={x} y1={lineTop} x2={x} y2={lineBottom} stroke="#D6D8E5" strokeDasharray="4 4" />
            <rect x={x - boxW / 2} y={pad} width={boxW} height={headerH - 4} rx="9" fill="#EEEBFF" stroke="#DAD4FC" />
            <text x={x} y={pad + 24} textAnchor="middle" fontSize="11.5" fontWeight="700" fill="#171923">
              {label}
            </text>
          </g>
        );
      })}

      {messages.map((m, idx) => {
        const x1 = xMap.get(m.from);
        const x2 = xMap.get(m.to);
        const y = lineTop + 30 + idx * rowH;
        const midX = (x1 + x2) / 2;
        const msgText = `${idx + 1}. ${m.text}`;
        const clipped = msgText.length > 38 ? msgText.slice(0, 37) + "…" : msgText;
        const pillW = Math.min(240, clipped.length * 6.3 + 20);
        return (
          <g key={`seq_${idx}`}>
            <line
              x1={x1}
              y1={y}
              x2={x2}
              y2={y}
              stroke="#6658E8"
              strokeWidth="1.75"
              strokeDasharray={m.dashed ? "5 4" : undefined}
              markerEnd="url(#rd-seq-arrow)"
            />
            <rect x={midX - pillW / 2} y={y - 22} width={pillW} height={18} rx="5" fill="#FFFFFF" stroke="#ECEEF6" />
            <text x={midX} y={y - 9} textAnchor="middle" fontSize="10.8" fontWeight="600" fill="#171923">
              {clipped}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

export function DiagramRenderer({ source }) {
  const [showSource, setShowSource] = useState(false);
  const [copied, setCopied] = useState(false);

  const parsed = useMemo(() => {
    const lines = String(source || "").replace(/\r\n/g, "\n").split("\n").filter((l) => l.trim());
    if (lines.length === 0) return null;
    const head = lines[0].trim().toLowerCase();
    if (head.startsWith("flowchart") || head.startsWith("graph")) {
      return parseFlowchart(lines);
    }
    if (head.startsWith("sequencediagram")) {
      return parseSequence(lines);
    }
    return null;
  }, [source]);

  function copyCode() {
    if (navigator?.clipboard?.writeText) {
      navigator.clipboard.writeText(source).catch(() => {});
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    }
  }

  return (
    <div className="diagram-card">
      <div className="diagram-header">
        <span style={{ display: "inline-flex", alignItems: "center", gap: 6, fontWeight: 600, fontSize: "0.77rem", color: "var(--text)" }}>
          <GitBranch size={13} color="var(--accent)" />
          {parsed?.kind === "sequence" ? "Sequence Diagram" : "Flowchart Diagram"}
        </span>
        <div style={{ display: "flex", gap: 6 }}>
          {parsed && (
            <button type="button" className="btn btn-ghost btn-sm" style={{ padding: "3px 8px", fontSize: "0.73rem" }} onClick={() => setShowSource((s) => !s)}>
              <Code2 size={12} /> {showSource ? "Visual" : "Mermaid"}
            </button>
          )}
          <button type="button" className="btn btn-ghost btn-sm" style={{ padding: "3px 8px", fontSize: "0.73rem" }} onClick={copyCode}>
            {copied ? <Check size={12} /> : <Copy size={12} />} {copied ? "Copied" : "Copy"}
          </button>
        </div>
      </div>

      {!parsed || showSource ? (
        <pre className="diagram-source"><code>{source}</code></pre>
      ) : (
        <div className="diagram-canvas">
          {parsed.kind === "sequence" ? <SequenceSVG model={parsed} /> : <FlowchartSVG model={parsed} />}
        </div>
      )}
    </div>
  );
}
