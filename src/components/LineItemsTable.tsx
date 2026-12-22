import type { LineItem, SourceRef } from "@contracts/types";
import { inr, number } from "@/lib/format";

export function LineItemsTable({ lines, detailed = false, onSource }: { lines: LineItem[]; detailed?: boolean; onSource: (source: SourceRef) => void }) {
  if (!lines.length) return <div className="empty-state">No itemized charges were extracted.</div>;
  return <div className="table-scroll"><table className="line-items"><thead><tr><th>Charge / evidence</th><th className="numeric">Billed</th>{detailed && <th className="numeric">Allowed</th>}<th className="numeric">Payable</th>{detailed && <th>Rule reason</th>}</tr></thead><tbody>{lines.map((line) => <tr key={line.id} className={line.payableAmount === 0 ? "line-excluded" : ""}>
    <td><button onClick={() => onSource(line.source)}>{line.description}</button><small>{line.source.fileName} · p.{line.source.pageNumber}</small></td>
    <td className="numeric">{inr(line.billedAmount)}</td>
    {detailed && <td className="numeric">{inr(line.allowedAmount)}</td>}
    <td className="numeric payable-cell">{inr(line.payableAmount)}</td>
    {detailed && <td className="reason-cell">{line.reason}{line.clauseIds.length > 0 && <small>Clauses {line.clauseIds.join(", ")}</small>}</td>}
  </tr>)}</tbody><tfoot><tr><td>Calculated line total</td><td className="numeric">{inr(lines.reduce((sum, line) => sum + line.billedAmount, 0))}</td>{detailed && <td className="numeric">{number(lines.reduce((sum, line) => sum + line.allowedAmount, 0))}</td>}<td className="numeric">{inr(lines.reduce((sum, line) => sum + line.payableAmount, 0))}</td>{detailed && <td />}</tr></tfoot></table></div>;
}
