import { useState } from "react";
import type { FollowUp } from "../types";
import { EvidenceLine } from "./EvidenceLine";

export function FollowUps({ items }: { items: FollowUp[] }) {
  const [openIndex, setOpenIndex] = useState<number | null>(null);

  return (
    <section className="followups rise">
      <h2>Уточнения по этому разбору</h2>
      <p className="lede">Вопросы и ответы уже подготовлены. Чата нет: ответ открывается под вопросом.</p>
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
                <p>{item.answer}</p>
                {item.evidence ? <EvidenceLine evidence={item.evidence} /> : null}
              </div>
            </div>
          </div>
        );
      })}
    </section>
  );
}
