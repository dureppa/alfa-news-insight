import { Tab, Tabs } from "@alfalab/core-components-tabs";
import { Typography } from "@alfalab/core-components-typography";
import { ArrowForwardCircleMIcon } from "@alfalab/icons-glyph/ArrowForwardCircleMIcon";
import { BellMIcon } from "@alfalab/icons-glyph/BellMIcon";
import { ChevronRightMIcon } from "@alfalab/icons-glyph/ChevronRightMIcon";
import { CrossMIcon } from "@alfalab/icons-glyph/CrossMIcon";
import { DocumentLinesMIcon } from "@alfalab/icons-glyph/DocumentLinesMIcon";
import { EyeMIcon } from "@alfalab/icons-glyph/EyeMIcon";
import { EyeOffMIcon } from "@alfalab/icons-glyph/EyeOffMIcon";
import { GearMIcon } from "@alfalab/icons-glyph/GearMIcon";
import { LogOutMIcon } from "@alfalab/icons-glyph/LogOutMIcon";
import { MailMIcon } from "@alfalab/icons-glyph/MailMIcon";
import { PlusCircleMIcon } from "@alfalab/icons-glyph/PlusCircleMIcon";
import { PlusMIcon } from "@alfalab/icons-glyph/PlusMIcon";
import { useState, type FC, type SVGProps } from "react";
import { Link } from "react-router-dom";
import {
  AccountsIcon,
  CardsIcon,
  CertificatesIcon,
  CounterpartiesIcon,
  CreatePaymentIcon,
  DownloadDocIcon,
  FlatCardArt,
  ImportDocIcon,
  InvoicesIcon,
  JoystickArt,
  OperationsIcon,
  PaymentsWorkIcon,
  PlusIcon,
  ProcurementIcon,
  RegistriesIcon,
  RequestsIcon,
  ServicesMark,
  StatementIcon,
  SummitArt,
} from "../bankGlyphs";
import { companyTitle } from "../companyName";
import { copy } from "../copy";
import { useProfile } from "../profile";

type Glyph = FC<SVGProps<SVGSVGElement>>;

const menu: Array<[string, Glyph, string?]> = [
  [copy.bankRequests, RequestsIcon, copy.bankNewBadge],
  [copy.bankNewPayment, PlusIcon],
  [copy.bankOperations, OperationsIcon],
  [copy.bankPaymentsWork, PaymentsWorkIcon],
  [copy.bankRegistries, RegistriesIcon],
  [copy.bankStatement, StatementIcon],
  [copy.bankAccounts, AccountsIcon],
  [copy.bankCounterparties, CounterpartiesIcon],
  [copy.bankCertificates, CertificatesIcon],
  [copy.bankInvoices, InvoicesIcon],
  [copy.bankCards, CardsIcon],
];

const tasks = [
  ["Подписать и отправить", "1", ""],
  ["В работе у банка", "7", ""],
  ["Отклонённые", "4", ""],
  ["Черновики", "1", "ab-count-muted"],
  ["Оплатить", "1", "ab-count-muted"],
  ["Доработать", "0", "ab-count-dim"],
  ["Принять предложение", "3", "ab-count-muted"],
] as const;

const money = {
  rub: 252_455_000_000,
  overdraft: 1_080_057_034_495,
  cny: 400_000,
  kzt: 4_000_000,
  transfer: 500_000_000,
  leasing: 7_500_000,
} as const;

const figures = new Intl.NumberFormat("ru-RU", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

function major(minor: number) {
  return figures.format(minor / 100);
}

export function BankHomePage() {
  const { profile } = useProfile();
  const [tab, setTab] = useState("summary");
  const company = companyTitle(profile?.companyName, profile?.companyId) || copy.profileNoCompany;
  const person = profile?.name || copy.bankUser;

  return (
    <div className="ab">
      <aside className="ab-side">
        <p className="ab-logo">
          <span className="ab-mark" aria-hidden="true">
            A
          </span>
          {copy.bankMark}
        </p>
        <p className="ab-all">
          <ServicesMark />
          {copy.bankAllServices}
        </p>
        <div className="ab-rule" aria-hidden="true" />
        <Link className="ab-entry" to="/home">
          <DocumentLinesMIcon width={18} height={18} />
          {copy.bankEntry}
        </Link>
        <ul className="ab-menu">
          {menu.map(([label, Icon, badge]) => (
            <li key={label}>
              <Icon width={18} height={18} />
              {label}
              {badge ? <span className="ab-new">{badge}</span> : null}
            </li>
          ))}
        </ul>
        <div className="ab-rule" aria-hidden="true" />
        <ul className="ab-menu">
          <li>
            <ProcurementIcon width={18} height={18} />
            {copy.bankProcurement}
          </li>
        </ul>
        <div className="ab-side-foot">
          <p className="ab-note">{copy.bankLede}</p>
          <p className="ab-menu-setup">
            <GearMIcon width={18} height={18} />
            {copy.bankMenu}
          </p>
        </div>
      </aside>
      <div className="ab-main">
        <header className="ab-top">
          <div className="ab-user">
            <MailMIcon width={20} height={20} />
            <BellMIcon width={20} height={20} />
            <span className="ab-split" aria-hidden="true" />
            <span className="ab-identity">
              <span>{company}</span>
              <span>{person}</span>
            </span>
            <span className="ab-split" aria-hidden="true" />
            <span className="ab-role">{copy.bankRole}</span>
            <span className="ab-split" aria-hidden="true" />
            <LogOutMIcon width={20} height={20} />
          </div>
        </header>
        <div className="ab-actions">
          <button className="ab-chip" type="button">
            <DownloadDocIcon width={18} height={18} />
            {copy.bankDownload}
          </button>
          <button className="ab-chip" type="button">
            <ImportDocIcon width={18} height={18} />
            {copy.bankImport}
          </button>
          <button className="ab-chip" type="button">
            <CreatePaymentIcon width={18} height={18} />
            {copy.bankCreatePayment}
          </button>
          <button className="ab-chip ab-chip-muted" type="button">
            {copy.bankMore}
          </button>
        </div>
        <Typography.Title className="visually-hidden" tag="h1" view="small">
          {copy.bankTitle}
        </Typography.Title>
        <section className="ab-hero">
          <article className="ab-bubble ab-balance">
            <p className="ab-sum">
              {major(money.rub)} <span>RUB</span>
            </p>
            <p className="ab-overdraft">
              <ArrowForwardCircleMIcon width={18} height={18} />
              <span>{major(money.overdraft)} RUB с овердрафтом</span>
            </p>
            <p className="ab-fx">
              <span>{major(money.cny)} CNY</span>
              <span className="ab-dot" aria-hidden="true" />
              <span>{major(money.kzt)} KZT</span>
              <span className="ab-dot" aria-hidden="true" />
              <span className="ab-more-fx">+5</span>
            </p>
            <div className="ab-balance-foot">
              <p className="ab-free">
                <PlusCircleMIcon className="ab-plus" width={20} height={20} />
                <span>
                  {copy.bankTransfer}{" "}
                  {new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 0 }).format(
                    money.transfer / 100,
                  )}{" "}
                  ₽
                </span>
                <span className="ab-approved">одобрено</span>
                <CrossMIcon className="ab-dismiss" width={18} height={18} />
              </p>
              <div className="ab-account-row">
                <span className="ab-account">
                  <span className="ab-account-icon">
                    <DocumentLinesMIcon width={18} height={18} />
                  </span>
                  <span>
                    {copy.bankAccounts}
                    <small>{copy.bankAccountsHint}</small>
                  </span>
                </span>
                <span className="ab-account">
                  <span className="ab-account-icon">
                    <PlusMIcon width={18} height={18} />
                  </span>
                  <span>{copy.bankOrderCard}</span>
                </span>
              </div>
              <div className="ab-links">
                <span>{copy.bankDetails}</span>
                <span>{copy.bankTariff}</span>
              </div>
            </div>
          </article>
          <article className="ab-bubble ab-tasks">
            <h2>{copy.bankTasks}</h2>
            <ul>
              {tasks.map(([label, count, tone]) => (
                <li key={label}>
                  <span>{label}</span>
                  <b className={tone ? `ab-count ${tone}` : "ab-count"}>{count}</b>
                </li>
              ))}
            </ul>
          </article>
          <article className="ab-bubble ab-smart">
            <h2>{copy.bankSmartCard}</h2>
            <p>{copy.bankSmartCardLede}</p>
            <FlatCardArt />
          </article>
        </section>
        <div className="ab-tabs">
          <Tabs selectedId={tab} onChange={(_event, payload) => setTab(String(payload.selectedId))}>
            <Tab id="summary" title={copy.bankSummary}>
              <div className="ab-grid">
                <article className="ab-widget">
                  <div className="ab-widget-head">
                    <h2>
                      {copy.bankActiveRequests}
                      <span className="ab-quiet">9</span>
                    </h2>
                    <ChevronRightMIcon width={20} height={20} />
                  </div>
                  <div className="ab-request">
                    <div>
                      <p>Лизинг</p>
                      <p className="ab-plain">75 000 ₽</p>
                      <p className="ab-muted">09.04.2026</p>
                    </div>
                    <div className="ab-request-side">
                      <span className="ab-sign">{copy.bankToSign}</span>
                      <span className="ab-progress">
                        {copy.bankOfFive}
                        <ProgressRing />
                      </span>
                    </div>
                  </div>
                  <p className="ab-factor">{copy.bankFactoring}</p>
                </article>
                <article className="ab-widget">
                  <div className="ab-widget-head">
                    <h2>{copy.bankRisk}</h2>
                    <ChevronRightMIcon width={20} height={20} />
                  </div>
                  <RiskGauge />
                </article>
                <div className="ab-stories">
                  <article className="ab-story">
                    <h2>{copy.bankStoryMoney}</h2>
                    <JoystickArt />
                  </article>
                  <article className="ab-story ab-story-summit">
                    <p className="ab-summit">
                      АЛЬФА-
                      <br />
                      САММИТ
                    </p>
                    <SummitArt />
                  </article>
                </div>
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
          <div className="ab-view">
            <span className="ab-view-on">
              <EyeMIcon width={20} height={20} />
            </span>
            <EyeOffMIcon width={20} height={20} />
            <GearMIcon width={20} height={20} />
          </div>
        </div>
      </div>
      <button className="ab-support" type="button" aria-label={copy.bankSupport}>
        <span className="ab-support-badge">1</span>
        <svg width="26" height="26" viewBox="0 0 26 26" aria-hidden="true">
          <path
            d="M6 7.5h14a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H11l-4.2 3.2V18.5H6a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2z"
            fill="#fff"
          />
          <path d="M8.5 12.2h9M8.5 15.2h6" stroke="#111" strokeWidth="1.6" strokeLinecap="round" />
        </svg>
      </button>
    </div>
  );
}

function ProgressRing() {
  const radius = 7;
  const turn = 2 * Math.PI * radius;
  return (
    <svg className="ab-ring" viewBox="0 0 20 20" width="18" height="18" aria-hidden="true">
      <circle cx="10" cy="10" r={radius} fill="none" stroke="#e4e6ea" strokeWidth="2.4" />
      <circle
        cx="10"
        cy="10"
        r={radius}
        fill="none"
        stroke="#2fc26e"
        strokeWidth="2.4"
        strokeLinecap="round"
        strokeDasharray={`${turn * 0.4} ${turn}`}
        transform="rotate(-90 10 10)"
      />
    </svg>
  );
}

function RiskGauge() {
  const cx = 110;
  const cy = 110;
  const radius = 96;
  const ring = 10;
  const dotRadius = 5.2;
  const angles = [0, 60, 120, 180, 240, 300];
  const fromDot = 300;
  const toDot = 120;
  const cap = (ring / 2 / radius) * (180 / Math.PI);
  const dotReach = (dotRadius / radius) * (180 / Math.PI);
  const whiteGap = 1.6;
  const inset = cap + dotReach + whiteGap;
  const point = (angle: number) => {
    const radian = ((angle - 90) * Math.PI) / 180;
    return { x: cx + Math.cos(radian) * radius, y: cy + Math.sin(radian) * radius };
  };
  const arc = (startAngle: number, endAngle: number) => {
    const start = point(startAngle);
    const end = point(endAngle);
    const span = (startAngle - endAngle + 360) % 360;
    return `M ${start.x} ${start.y} A ${radius} ${radius} 0 ${span > 180 ? 1 : 0} 0 ${end.x} ${end.y}`;
  };
  const green = arc(fromDot - inset, toDot + inset);
  const gaps = [
    arc(fromDot - dotReach, fromDot - dotReach - whiteGap),
    arc(toDot + dotReach + whiteGap, toDot + dotReach),
  ];

  return (
    <div className="ab-gauge">
      <svg viewBox="0 0 220 220" aria-hidden="true">
        <circle cx={cx} cy={cy} r={radius} fill="none" stroke="#e6e8ee" strokeWidth={ring} />
        <path d={green} fill="none" stroke="#2fc26e" strokeWidth={ring} strokeLinecap="round" />
        {gaps.map((gap) => (
          <path key={gap} d={gap} fill="none" stroke="#fff" strokeWidth={ring + 2} />
        ))}
        {angles.map((angle) => {
          const dot = point(angle);
          return <circle key={angle} cx={dot.x} cy={dot.y} r={dotRadius} fill="#d7dbe3" />;
        })}
      </svg>
      <div className="ab-gauge-copy">
        <svg className="ab-cup" viewBox="0 0 28 28" width="26" height="26" aria-hidden="true">
          <path d="M9.2 11c.5-2.8 1-2.8 1-5.2M15.2 11c.5-2.8 1-2.8 1-5.2" />
          <path d="M7 13.2h10.2c.5 4.6-.6 7.6-5.1 8.6-4.5-1-5.6-4-5.1-8.6z" />
          <path d="M17.2 15.4h3a3 3 0 0 1 0 6h-2.6" />
        </svg>
        <p className="ab-risk">{copy.bankLowRisk}</p>
        <p className="ab-gauge-note">{copy.bankCompanyActions}</p>
      </div>
    </div>
  );
}
