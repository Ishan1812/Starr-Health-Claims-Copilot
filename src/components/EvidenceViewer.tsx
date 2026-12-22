import { useEffect, useRef, useState } from "react";
import { ExternalLink, FileImage, FileText } from "lucide-react";
import type { ClaimDocumentView, SourceRef } from "@contracts/types";

function HighlightedText({ text, excerpt }: { text: string; excerpt?: string }) {
  const position = excerpt ? text.toLowerCase().indexOf(excerpt.toLowerCase()) : -1;
  if (!excerpt || position < 0) return <>{text}</>;
  return <>{text.slice(0, position)}<mark>{text.slice(position, position + excerpt.length)}</mark>{text.slice(position + excerpt.length)}</>;
}

function PageImage({ url, label, box, onError }: { url: string; label: string; box?: SourceRef["box"]; onError: () => void }) {
  const highlight = useRef<HTMLDivElement>(null);
  const [loaded, setLoaded] = useState(false);
  useEffect(() => {
    const mark = highlight.current, paper = mark?.closest<HTMLElement>(".document-paper");
    if (loaded && box && mark && paper) paper.scrollTo({ top: mark.offsetTop - paper.clientHeight / 2, behavior: "smooth" });
  }, [loaded, box]);
  const pad = 0.006;
  return <div className="page-image">
    <img src={url} alt={label} onLoad={() => setLoaded(true)} onError={onError} />
    {loaded && box && <div ref={highlight} className="page-highlight" style={{
      left: `${(box[0] - pad) * 100}%`, top: `${(box[1] - pad) * 100}%`,
      width: `${(box[2] - box[0] + 2 * pad) * 100}%`, height: `${(box[3] - box[1] + 2 * pad) * 100}%`,
    }} />}
  </div>;
}

export function EvidenceViewer({ documents, selectedDocument, source, onSelect }: {
  documents: ClaimDocumentView[];
  selectedDocument: ClaimDocumentView | undefined;
  source: SourceRef | null;
  onSelect: (id: number) => void;
}) {
  const [view, setView] = useState<"page" | "text">("page");
  const [broken, setBroken] = useState<number[]>([]);
  if (!selectedDocument) return <div className="evidence-empty"><FileText size={28} /><p>No document evidence is available.</p></div>;
  const active = source?.fileName === selectedDocument.fileName && source.pageNumber === selectedDocument.pageNumber ? source : null;
  const imageUrl = broken.includes(selectedDocument.id) ? null : selectedDocument.imageUrl;
  const showImage = view === "page" && imageUrl;
  return <div className="evidence-layout">
    <div className="evidence-main">
      <div className="evidence-toolbar">
        <div><strong>{selectedDocument.fileName}</strong><span>Page {selectedDocument.pageNumber} · {selectedDocument.documentType}</span></div>
        <div className="view-toggle">
          <button aria-pressed={Boolean(showImage)} disabled={!imageUrl} onClick={() => setView("page")}>Page</button>
          <button aria-pressed={!showImage} onClick={() => setView("text")}>Text read</button>
        </div>
        {selectedDocument.url && <a href={selectedDocument.url} target="_blank" rel="noreferrer">Original <ExternalLink size={14} /></a>}
      </div>
      <div className={showImage ? "document-paper has-image" : "document-paper"} tabIndex={0} aria-label={`${selectedDocument.fileName}, page ${selectedDocument.pageNumber}`}>
        {showImage
          ? <PageImage key={selectedDocument.id} url={imageUrl} label={`${selectedDocument.documentType} page`} box={active?.box} onError={() => setBroken((current) => [...current, selectedDocument.id])} />
          : <pre><HighlightedText text={selectedDocument.text} excerpt={active?.excerpt} /></pre>}
      </div>
      <div className="evidence-caption"><span className={selectedDocument.confidence >= 75 ? "confidence-good" : "confidence-low"}>{selectedDocument.confidence}% reading confidence</span><span>{active ? "The highlight marks where this value was read" : "Select a field or charge to see where it was read"}</span></div>
    </div>
    <div className="document-thumbs" aria-label="Claim documents">{documents.map((document) => <button key={document.id} className={document.id === selectedDocument.id ? "document-thumb active" : "document-thumb"} onClick={() => onSelect(document.id)} aria-pressed={document.id === selectedDocument.id}>
      {/\.(jpe?g|png|tiff?)$/i.test(document.fileName) ? <FileImage size={16} /> : <FileText size={16} />}
      <span>{document.fileName}<small>p.{document.pageNumber} · {document.documentType}</small></span>
    </button>)}</div>
  </div>;
}
