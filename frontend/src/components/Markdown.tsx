import type { ReactNode } from "react";

/** Sous-ensemble de Markdown produit par les rapports. Jamais de HTML : le contenu vient
 *  de documents non fiables et reste du texte. */
export function Markdown({ text }: { text: string }) {
  const blocks: ReactNode[] = [];
  let items: string[] = [];
  let rows: string[][] = [];
  const flush = () => {
    if (rows.length > 2) blocks.push(<Table key={blocks.length} rows={rows} />);
    rows = [];
    if (items.length === 0) return;
    blocks.push(<ul key={blocks.length}>{items.map((item, index) => <li key={index}>{inline(item)}</li>)}</ul>);
    items = [];
  };
  for (const line of text.split(/[\r\n]+/)) {
    if (line.startsWith("|")) {
      rows.push(line.slice(1, -1).split(/(?<!\\)\|/).map((cell) => cell.trim().replaceAll("\\|", "|")));
      continue;
    }
    if (line.startsWith("- ")) {
      items.push(line.slice(2));
      continue;
    }
    flush();
    if (line.startsWith("## ")) blocks.push(<h3 key={blocks.length}>{line.slice(3)}</h3>);
    else if (line.startsWith("# ")) blocks.push(<h2 key={blocks.length}>{line.slice(2)}</h2>);
    else if (line.trim()) blocks.push(<p key={blocks.length}>{inline(line)}</p>);
  }
  flush();
  return <div className="markdown">{blocks}</div>;
}

/** Deuxième ligne : séparateur « |---| ». */
function Table({ rows: [head, , ...body] }: { rows: string[][] }) {
  const tone = (index: number) => (index && body.some((row) => /^[-+]?\d/.test(row[index] ?? "")) ? "num" : undefined);
  return (
    <table>
      <thead><tr>{head.map((cell, index) => <th key={index} className={tone(index)}>{cell}</th>)}</tr></thead>
      <tbody>
        {body.map((row, line) => (
          <tr key={line}>{row.map((cell, index) => <td key={index} className={tone(index)}>{cell}</td>)}</tr>
        ))}
      </tbody>
    </table>
  );
}

const inline = (text: string): ReactNode[] =>
  text.split(/([*]{2}[^*]+[*]{2}|[*][^*]+[*])/).map((part, index) => {
    if (part.startsWith("**") && part.length > 4) return <strong key={index}>{part.slice(2, -2)}</strong>;
    if (part.startsWith("*") && part.length > 2) return <em key={index}>{part.slice(1, -1)}</em>;
    return part;
  });
