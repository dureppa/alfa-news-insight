import { Amount } from "@alfalab/core-components-amount";
import { Button } from "@alfalab/core-components-button";
import { Tab, Tabs } from "@alfalab/core-components-tabs";
import { Typography } from "@alfalab/core-components-typography";
import { useState } from "react";
import { Link } from "react-router-dom";
import { copy } from "../copy";

const menu = [
  copy.bankRequests,
  copy.bankNewPayment,
  copy.bankOperations,
  copy.bankPaymentsWork,
  copy.bankRegistries,
  copy.bankStatement,
  copy.bankAccounts,
  copy.bankCounterparties,
  copy.bankCertificates,
  copy.bankInvoices,
  copy.bankCards,
  copy.bankProcurement,
];

const tasks = [
  ["Подписать и отправить", "1"],
  ["В работе у банка", "7"],
  ["Отклонённые", "4"],
  ["Черновики", "1"],
  ["Оплатить", "1"],
  ["Доработать", "0"],
  ["Принять предложение", "3"],
] as const;

const money = {
  rub: 252_455_000_000,
  overdraft: 1_080_057_034_495,
  cny: 400_000,
  kzt: 4_000_000,
  transfer: 500_000_000,
  leasing: 7_500_000,
} as const;

export function BankHomePage() {
  const [tab, setTab] = useState("summary");

  return (
    <div className="ab">
      <aside className="ab-side">
        <p className="ab-logo">
          <span className="ab-mark" aria-hidden="true">
            A
          </span>
          {copy.bankMark}
        </p>
        <p className="ab-all">{copy.bankAllServices}</p>
        <Link className="ab-entry" to="/welcome">
          {copy.bankEntry}
        </Link>
        <ul className="ab-menu">
          {menu.map((label) => (
            <li key={label}>{label}</li>
          ))}
        </ul>
        <p className="ab-menu-setup">{copy.bankMenu}</p>
        <p className="ab-note">{copy.bankLede}</p>
      </aside>
      <div className="ab-main">
        <header className="ab-top">
          <div className="ab-actions">
            <Button view="secondary" size={40} type="button">
              {copy.bankDownload}
            </Button>
            <Button view="secondary" size={40} type="button">
              {copy.bankImport}
            </Button>
            <Button view="secondary" size={40} type="button">
              {copy.bankCreatePayment}
            </Button>
            <Button view="secondary" size={40} type="button">
              {copy.bankMore}
            </Button>
          </div>
          <div className="ab-user">
            <span className="ab-company">{copy.bankCompany}</span>
            <span>{copy.bankUser}</span>
            <span className="ab-role">{copy.bankRole}</span>
          </div>
        </header>
        <Typography.Title className="visually-hidden" tag="h1" view="small">
          {copy.bankTitle}
        </Typography.Title>
        <section className="ab-hero">
          <article className="ab-balance">
            <Amount
              bold="full"
              className="ab-sum"
              currency="RUR"
              minority={100}
              value={money.rub}
              view="withZeroMinorPart"
            />
            <p className="ab-overdraft">
              <Amount
                currency="RUR"
                minority={100}
                value={money.overdraft}
                view="withZeroMinorPart"
              />{" "}
              с овердрафтом
            </p>
            <p className="ab-fx">
              <Amount currency="CNY" minority={100} value={money.cny} view="withZeroMinorPart" />
              <Amount currency="KZT" minority={100} value={money.kzt} view="withZeroMinorPart" />
            </p>
            <p className="ab-free">
              {copy.bankTransfer}{" "}
              <Amount currency="RUR" minority={100} transparentMinor value={money.transfer} />
            </p>
            <div className="ab-balance-actions">
              <span>
                {copy.bankAccounts}
                <small>{copy.bankAccountsHint}</small>
              </span>
              <span>{copy.bankOrderCard}</span>
            </div>
          </article>
          <article className="ab-panel">
            <h2>{copy.bankTasks}</h2>
            <ul>
              {tasks.map(([label, count]) => (
                <li key={label}>
                  <span>{label}</span>
                  <b>{count}</b>
                </li>
              ))}
            </ul>
          </article>
          <article className="ab-card">
            <h2>{copy.bankSmartCard}</h2>
            <p>{copy.bankSmartCardLede}</p>
          </article>
        </section>
        <Tabs selectedId={tab} onChange={(_event, payload) => setTab(String(payload.selectedId))}>
          <Tab id="summary" title={copy.bankSummary}>
            <div className="ab-grid">
              <article className="ab-widget">
                <h2>{copy.bankActiveRequests}</h2>
                <p>Лизинг</p>
                <Amount currency="RUR" minority={100} value={money.leasing} />
                <p className="ab-muted">09.04.2026</p>
              </article>
              <article className="ab-widget">
                <h2>{copy.bankRisk}</h2>
                <p className="ab-risk">{copy.bankLowRisk}</p>
              </article>
              <article className="ab-promo">
                <p>Как получать деньги на бизнес</p>
              </article>
            </div>
          </Tab>
          <Tab id="accounts" title={copy.bankAccountsTab}>
            <p className="ab-muted">{copy.bankShellNote}</p>
          </Tab>
          <Tab id="multibank" title={copy.bankMultibank}>
            <p className="ab-muted">{copy.bankShellNote}</p>
          </Tab>
          <Tab id="metals" title={copy.bankMetals}>
            <p className="ab-muted">{copy.bankShellNote}</p>
          </Tab>
        </Tabs>
      </div>
    </div>
  );
}
