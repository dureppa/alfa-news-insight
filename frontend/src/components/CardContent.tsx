import { Fragment } from "react";
import { Link } from "react-router-dom";
import { cardFieldsForView, impactLabels, type CardFieldView, type CardSurface } from "../protocol";
import type { CardField, ImpactKind } from "../types";
import { NewsTime } from "./NewsTime";
import { externalHref } from "./EvidenceLine";

type Navigation = { to: string; state?: unknown; onOpen?: () => void };

function isImpactKind(value: string): value is ImpactKind {
  return value === "risk" || value === "opportunity" || value === "watch";
}

function FieldLine({
  field,
  titleAs,
  navigation,
  inlineSource,
}: {
  field: CardFieldView;
  titleAs: "h1" | "h2";
  navigation?: Navigation;
  inlineSource?: CardFieldView;
}) {
  if (field.role === "badge") {
    const label = isImpactKind(field.value) ? impactLabels[field.value] : field.value;
    return <span className={`impact impact-${field.value}`}>{label}</span>;
  }
  if (field.role === "time") {
    return <NewsTime value={field.value} />;
  }
  if (field.role === "source") {
    const href = externalHref(field.href);
    return href ? (
      <a className="card-source" href={href} target="_blank" rel="noopener noreferrer">
        {field.value} <span aria-hidden="true">↗</span>
      </a>
    ) : (
      <span className="card-source">{field.value}</span>
    );
  }
  if (field.role === "title") {
    const Title = titleAs;
    return (
      <Title>
        {navigation ? (
          <Link
            className="card-text-link"
            to={navigation.to}
            state={navigation.state}
            onClick={navigation.onOpen}
          >
            {field.value}
          </Link>
        ) : (
          field.value
        )}
      </Title>
    );
  }
  if (field.id === "summary") {
    return (
      <p>
        {navigation ? (
          <Link
            className="card-text-link"
            to={navigation.to}
            state={navigation.state}
            onClick={navigation.onOpen}
          >
            {field.value}
          </Link>
        ) : (
          field.value
        )}
        {inlineSource ? (
          <>
            {" "}
            · <FieldLine field={inlineSource} titleAs={titleAs} />
          </>
        ) : null}
      </p>
    );
  }
  return <p>{field.value}</p>;
}

export function CardContent({
  fields,
  surface,
  titleAs,
  hideMeta = false,
  navigation,
}: {
  fields: CardField[];
  surface: CardSurface;
  titleAs: "h1" | "h2";
  hideMeta?: boolean;
  navigation?: Navigation;
}) {
  const view = cardFieldsForView(fields, surface).filter(
    (field) => !hideMeta || (field.role !== "badge" && field.role !== "time"),
  );
  const inlineSource =
    surface === "feed" && view.some((field) => field.id === "summary")
      ? view.find((field) => field.role === "source" && externalHref(field.href))
      : undefined;
  const blocks: Array<
    { kind: "meta"; items: CardFieldView[] } | { kind: "line"; item: CardFieldView }
  > = [];

  for (const field of view) {
    if (field === inlineSource) continue;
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
            <FieldLine
              field={block.item}
              titleAs={titleAs}
              navigation={navigation}
              inlineSource={block.item.id === "summary" ? inlineSource : undefined}
            />
          </Fragment>
        ),
      )}
    </>
  );
}
