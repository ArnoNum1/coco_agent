import type { ReactNode } from "react";

function renderInline(text: string): ReactNode[] {
  const parts: ReactNode[] = [];
  const re = /(\*\*[^*]+\*\*|`[^`]+`)/g;
  let last = 0;
  let key = 0;
  let match: RegExpExecArray | null = re.exec(text);
  while (match !== null) {
    if (match.index > last) parts.push(text.slice(last, match.index));
    const token = match[0];
    if (token.indexOf("**") === 0) {
      parts.push(<strong key={key++}>{token.slice(2, -2)}</strong>);
    } else {
      parts.push(<code key={key++}>{token.slice(1, -1)}</code>);
    }
    last = match.index + token.length;
    match = re.exec(text);
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

const SVG_ALLOWED_TAGS = new Set([
  "svg", "g", "path", "circle", "ellipse", "rect", "line", "polyline", "polygon",
  "text", "tspan", "defs", "lineargradient", "radialgradient", "stop", "clippath",
  "mask", "marker", "pattern", "filter", "fegaussianblur", "feoffset", "femerg",
  "femergenode", "fecolormatrix", "fedropshadow", "fecomposite", "feblend",
  "title", "desc", "animate", "animatetransform", "animatemotion", "set",
]);

const SVG_ALLOWED_ATTRS = new Set([
  "viewbox", "width", "height", "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry",
  "d", "points", "fill", "fill-opacity", "fill-rule", "stroke", "stroke-width", "stroke-opacity",
  "stroke-linecap", "stroke-linejoin", "stroke-dasharray", "stroke-dashoffset", "opacity",
  "transform", "transform-origin", "font-family", "font-size", "font-weight", "text-anchor",
  "dominant-baseline", "letter-spacing", "dx", "dy", "rotate", "offset", "stop-color",
  "stop-opacity", "gradientunits", "gradienttransform", "spreadmethod", "clippathunits",
  "maskunits", "patternunits", "patterncontentunits", "markerwidth", "markerheight", "refx",
  "refy", "orient", "id", "class", "xmlns", "preserveaspectratio", "attributename",
  "attributetype", "values", "from", "to", "by", "dur", "repeatcount", "begin", "end",
  "keytimes", "keysplines", "calcmode", "type", "additive", "accumulate", "restart", "min",
  "max", "keypoints", "filter", "filterunits", "stddeviation", "in", "in2", "result", "mode",
  "operator", "paint-order", "vector-effect",
]);

function sanitizeSvg(raw: string): string {
  try {
    const doc = new DOMParser().parseFromString(raw, "image/svg+xml");
    if (doc.getElementsByTagName("parsererror").length > 0) return "";
    const root = doc.documentElement;
    if (!root || (root.localName || "").toLowerCase() !== "svg") return "";
    const cleanEl = (el: Element, isRoot: boolean) => {
      const tag = (el.localName || el.tagName || "").toLowerCase();
      if (!isRoot && !SVG_ALLOWED_TAGS.has(tag)) {
        el.remove();
        return;
      }
      for (const attr of Array.from(el.attributes)) {
        const name = attr.name.toLowerCase();
        const value = attr.value || "";
        if (!SVG_ALLOWED_ATTRS.has(name)) {
          el.removeAttribute(attr.name);
          continue;
        }
        if (/javascript:|data:|vbscript:/i.test(value)) {
          el.removeAttribute(attr.name);
          continue;
        }
        if (/url\s*\(/i.test(value) && !/^url\(\s*#[\w-]+\s*\)$/i.test(value.trim())) {
          el.removeAttribute(attr.name);
          continue;
        }
      }
      if (isRoot) {
        el.setAttribute("xmlns", "http://www.w3.org/2000/svg");
        if (!el.getAttribute("viewBox")) el.setAttribute("viewBox", "0 0 320 160");
      }
      for (const child of Array.from(el.children)) cleanEl(child, false);
    };
    cleanEl(root, true);
    return new XMLSerializer().serializeToString(root);
  } catch {
    return "";
  }
}

function splitSvgSegments(text: string): Array<{ kind: "text" | "svg"; value: string }> {
  const segments: Array<{ kind: "text" | "svg"; value: string }> = [];
  const re = /<svg[\s\S]*?<\/svg>/gi;
  let last = 0;
  let match: RegExpExecArray | null = re.exec(text);
  while (match !== null) {
    if (match.index > last) segments.push({ kind: "text", value: text.slice(last, match.index) });
    segments.push({ kind: "svg", value: match[0] });
    last = match.index + match[0].length;
    match = re.exec(text);
  }
  if (last < text.length) segments.push({ kind: "text", value: text.slice(last) });
  return segments;
}

function renderTextBlocks(raw: string, nextKey: () => number): ReactNode[] {
  const lines = raw.replace(/\r\n/g, "\n").split("\n");
  const blocks: ReactNode[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (line.trim().indexOf("```") === 0) {
      const codeLines: string[] = [];
      i++;
      while (i < lines.length && lines[i].trim().indexOf("```") !== 0) {
        codeLines.push(lines[i]);
        i++;
      }
      i++;
      blocks.push(<pre key={nextKey()} className="mdcode"><code>{codeLines.join("\n")}</code></pre>);
      continue;
    }
    const heading = /^(#{1,4})\s+(.*)$/.exec(line);
    if (heading) {
      const level = heading[1].length;
      const content = renderInline(heading[2]);
      if (level === 1) blocks.push(<h4 key={nextKey()} className="mdh1">{content}</h4>);
      else if (level === 2) blocks.push(<div key={nextKey()} className="mdh2">{content}</div>);
      else blocks.push(<div key={nextKey()} className="mdh3">{content}</div>);
      i++;
      continue;
    }
    if (/^\s*[-*]\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*[-*]\s+/, ""));
        i++;
      }
      blocks.push(
        <ul key={nextKey()} className="mdlist">
          {items.map((item, idx) => <li key={idx}>{renderInline(item)}</li>)}
        </ul>,
      );
      continue;
    }
    if (/^\s*\d+\.\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*\d+\.\s+/, ""));
        i++;
      }
      blocks.push(
        <ol key={nextKey()} className="mdlist">
          {items.map((item, idx) => <li key={idx}>{renderInline(item)}</li>)}
        </ol>,
      );
      continue;
    }
    if (line.trim() === "") {
      i++;
      continue;
    }
    const para: string[] = [];
    while (
      i < lines.length &&
      lines[i].trim() !== "" &&
      !/^(#{1,4})\s+/.test(lines[i]) &&
      !/^\s*[-*]\s+/.test(lines[i]) &&
      !/^\s*\d+\.\s+/.test(lines[i]) &&
      lines[i].trim().indexOf("```") !== 0
    ) {
      para.push(lines[i]);
      i++;
    }
    blocks.push(<p key={nextKey()} className="mdp">{renderInline(para.join(" "))}</p>);
  }
  return blocks;
}

export function MarkdownView({ text }: { text: string }) {
  const clean = text.replace(/\r\n/g, "\n");
  const blocks: ReactNode[] = [];
  let key = 0;
  const nextKey = () => key++;
  if (!clean.trim()) {
    return <div className="mdview"><p className="mdp">（空）</p></div>;
  }
  for (const segment of splitSvgSegments(clean)) {
    if (segment.kind === "svg") {
      const safe = sanitizeSvg(segment.value);
      if (safe) {
        blocks.push(<div key={nextKey()} className="mdsvg" dangerouslySetInnerHTML={{ __html: safe }} />);
      } else {
        blocks.push(<p key={nextKey()} className="mdp">{segment.value.trim()}</p>);
      }
      continue;
    }
    if (!segment.value.trim()) continue;
    blocks.push(...renderTextBlocks(segment.value, nextKey));
  }
  return <div className="mdview">{blocks.length > 0 ? blocks : <p className="mdp">（空）</p>}</div>;
}
