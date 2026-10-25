import { useState } from "react";
import { copy } from "../copy";
import type { FollowUp } from "../types";
import { EvidenceLine } from "./EvidenceLine";

export function FollowUps({ items, insightId }: { items: FollowUp[]; insightId?: string }) {
  const [openIndex, setOpenIndex] = useState<number | null>(null);

  return (
    <section className="followups rise">
      <h2>{copy.followupsTitle}</h2>
      <p className="lede">{copy.followupsLede}</p>
      {items.map((item, index) => {
        const open = openIndex === index;
        return (
          <div className={open ? "followup open" : "followup"} key={item.question}>
            <button
              type="button"
              aria-expanded={open}
              onClick={() => setOpenIndex(open ? null : index)}
            >
              <span aria-hidden="true">{open ? "▾" : "▸"}</span>
              {item.question}
            </button>
            <div className="followup-body" aria-hidden={!open}>
              <div>
                <p className="claim claim-model">{copy.followupKind}</p>
                <p className="agent-text">{item.answer}</p>
                {item.evidence ? (
                  <EvidenceLine evidence={item.evidence} insightId={insightId} />
                ) : null}
              </div>
            </div>
          </div>
        );
      })}
    </section>
  );
}
