import { Fragment } from "react";
import { cardFieldsForView, impactLabels, type CardFieldView, type CardSurface } from "../protocol";
import type { CardField, ImpactKind } from "../types";
import { NewsTime } from "./NewsTime";

function isImpactKind(value: string): value is ImpactKind {
  return value === "risk" || value === "opportunity" || value === "watch";
}

function FieldLine({ field, titleAs }: { field: CardFieldView; titleAs: "h1" | "h2" }) {
  if (field.role === "badge") {
    const label = isImpactKind(field.value) ? impactLabels[field.value] : field.value;
    return <span className={`impact impact-${field.value}`}>{label}</span>;
  }
  if (field.role === "time") {
    return <NewsTime value={field.value} />;
  }
  if (field.role === "source") {
    return <span className="card-source">{field.value}</span>;
  }
  if (field.role === "title") {
    const Title = titleAs;
    return <Title>{field.value}</Title>;
  }
  return <p>{field.value}</p>;
}

export function CardContent({
  fields,
  surface,
  titleAs,
  hideMeta = false,
}: {
  fields: CardField[];
  surface: CardSurface;
  titleAs: "h1" | "h2";
  hideMeta?: boolean;
}) {
  const view = cardFieldsForView(fields, surface).filter(
    (field) => !hideMeta || (field.role !== "badge" && field.role !== "time"),
  );
  const blocks: Array<
    { kind: "meta"; items: CardFieldView[] } | { kind: "line"; item: CardFieldView }
  > = [];

  for (const field of view) {
    const previous = blocks[blocks.length - 1];
    const isMeta =
      field.role === "badge" ||
      field.role === "time" ||
      (field.role === "source" && surface === "detail");
    if (isMeta && previous?.kind === "meta") {
      previous.items.push(field);
      continue;
    }
    if (isMeta) {
      blocks.push({ kind: "meta", items: [field] });
      continue;
    }
    blocks.push({ kind: "line", item: field });
  }

  return (
    <>
      {blocks.map((block) =>
        block.kind === "meta" ? (
          <div className="card-meta" key={block.items.map((item) => item.id).join("-")}>
            {block.items.map((item) => (
              <FieldLine key={`${item.role}-${item.id}`} field={item} titleAs={titleAs} />
            ))}
          </div>
        ) : (
          <Fragment key={`${block.item.role}-${block.item.id}`}>
            <FieldLine field={block.item} titleAs={titleAs} />
          </Fragment>
        ),
      )}
    </>
  );
}
