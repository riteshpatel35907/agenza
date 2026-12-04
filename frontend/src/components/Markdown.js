/**
 * Renders the report's Markdown as React elements.
 *
 * The text comes from the web by way of an LLM, so it is untrusted. This never
 * uses dangerouslySetInnerHTML: React escapes every string, and the only links
 * that can appear are http(s) ones matched by the patterns below.
 */

// code | **bold** | [text](url) | bare url | [n] citation
const INLINE = /(`[^`]+`)|(\*\*[^*]+\*\*)|(\[[^\]]+\]\(https?:\/\/[^\s)]+\))|(https?:\/\/[^\s<)]+)|(\[\d{1,3}\])/g;

function ExternalLink({ href, children }) {
  return (
    <a href={href} target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  );
}

function renderInline(text, keyPrefix, citations = []) {
  const re = new RegExp(INLINE.source, "g");
  const out = [];
  let last = 0;
  let n = 0;
  let m;

  while ((m = re.exec(text)) !== null) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const token = m[0];
    const key = `${keyPrefix}-${n++}`;

    if (m[1]) {
      out.push(<code key={key}>{token.slice(1, -1)}</code>);
    } else if (m[2]) {
      out.push(<strong key={key}>{token.slice(2, -2)}</strong>);
    } else if (m[3]) {
      const link = token.match(/^\[([^\]]+)\]\((.+)\)$/);
      out.push(
        <ExternalLink key={key} href={link[2]}>
          {link[1]}
        </ExternalLink>
      );
    } else if (m[5]) {
      // [n] -> a small chip that jumps to the n-th source (only if that source exists)
      const href = citations[Number(token.slice(1, -1)) - 1];
      out.push(
        href ? (
          <a key={key} className="cite-chip" href={href} target="_blank" rel="noopener noreferrer" title={href}>
            {token.slice(1, -1)}
          </a>
        ) : (
          token
        )
      );
    } else {
      const url = token.replace(/[.,;:!?]+$/, ""); // trailing punctuation isn't part of the URL
      out.push(
        <ExternalLink key={key} href={url}>
          {url}
        </ExternalLink>
      );
      if (url.length < token.length) out.push(token.slice(url.length));
    }
    last = m.index + token.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

const UL = /^\s*[-*]\s+(.*)/;
const OL = /^\s*\d+\.\s+(.*)/;
const HEADING = /^(#{1,3})\s+(.*)/;

function splitRow(row) {
  return row.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
}

export default function Markdown({ text, citations = [] }) {
  const lines = text.split("\n");
  const blocks = [];
  let i = 0;
  let b = 0; // block counter, used for stable keys

  while (i < lines.length) {
    const line = lines[i];
    const id = `b${b++}`;

    // Table: consecutive lines that start with "|"
    if (/^\s*\|/.test(line)) {
      const rows = [];
      while (i < lines.length && /^\s*\|/.test(lines[i])) rows.push(lines[i++]);
      const data = rows.filter((r) => !/^\s*\|?[\s:|-]+\|?\s*$/.test(r)).map(splitRow); // drop |---|---|
      if (data.length) {
        blocks.push(
          <div className="table-wrap" key={id}>
            <table>
              <thead>
                <tr>
                  {data[0].map((cell, j) => (
                    <th key={j}>{renderInline(cell, `${id}h${j}`, citations)}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.slice(1).map((row, r) => (
                  <tr key={r}>
                    {row.map((cell, j) => (
                      <td key={j}>{renderInline(cell, `${id}r${r}c${j}`, citations)}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        );
      }
      continue;
    }

    // Lists: consecutive lines of the same kind
    const listRe = UL.test(line) ? UL : OL.test(line) ? OL : null;
    if (listRe) {
      const items = [];
      while (i < lines.length && listRe.test(lines[i])) items.push(lines[i++].match(listRe)[1]);
      const Tag = listRe === UL ? "ul" : "ol";
      blocks.push(
        <Tag key={id}>
          {items.map((item, j) => (
            <li key={j}>{renderInline(item, `${id}i${j}`, citations)}</li>
          ))}
        </Tag>
      );
      continue;
    }

    const heading = line.match(HEADING);
    if (heading) {
      const Tag = `h${heading[1].length}`;
      blocks.push(<Tag key={id}>{renderInline(heading[2], id, citations)}</Tag>);
    } else if (line.trim()) {
      blocks.push(<p key={id}>{renderInline(line, id, citations)}</p>);
    }
    i++;
  }

  return <>{blocks}</>;
}