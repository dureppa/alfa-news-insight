import { Fragment } from "react";
import type { Evidence } from "../types";
import { EvidenceLabel, EvidenceLine, externalHref } from "./EvidenceLine";

/** Numeric references use the server-validated order of the reply's evidence. */
export function ChatAnswer({
  answer,
  evidence,
  insightId,
}: {
  answer: string;
  evidence: Evidence[];
  insightId?: string;
}) {
  return (
    <p className="chat-answer">
      {answer.split(/(\[\d+\])/).map((part, index) => {
        const match = /^\[(\d+)\]$/.exec(part);
        const source = match ? evidence[Number(match[1]) - 1] : undefined;
        return (
          <Fragment key={index}>
            {source ? (
              <span className="chat-reference" title={source.sourceName || source.label}>
                <EvidenceLabel
                  evidence={source}
                  insightId={insightId}
                  referenceNumber={Number(match?.[1])}
                >
                  {part}
                </EvidenceLabel>
              </span>
            ) : (
              part
            )}
          </Fragment>
        );
      })}
    </p>
  );
}

export function ChatSources({ evidence, insightId }: { evidence: Evidence[]; insightId?: string }) {
  const groups = new Map<string, Evidence[]>();
  for (const [index, item] of evidence.entries()) {
    const original = externalHref(item.originalUrl);
    const key = JSON.stringify([
      original ?? item.url ?? `unlinked:${index}`,
      item.page,
      item.publishedAt,
    ]);
    const group = groups.get(key) ?? [];
    group.push(item);
    groups.set(key, group);
  }
  return (
    <div className="chat-sources">
      {Array.from(groups, ([key, items]) => (
        <EvidenceLine
          key={key}
          evidence={items[0]}
          fragments={items.slice(1)}
          insightId={insightId}
        />
      ))}
    </div>
  );
}
