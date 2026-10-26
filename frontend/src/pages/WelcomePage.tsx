import { Button } from "@alfalab/core-components-button";
import { Input } from "@alfalab/core-components-input";
import { useEffect, useState, type FormEvent } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { ApiError, fetchCompanies, fetchOptions } from "../api";
import { WelcomeBackdrop, WelcomeTicker, WelcomeVisual } from "../components/WelcomeVisual";
import { WelcomeTeam } from "../components/WelcomeTeam";
import { companyChoiceLabel, companyTitle } from "../companyName";
import { copy } from "../copy";
import { useProfile } from "../profile";
import type { CompanyHit, CompanySearch, Option } from "../types";
import { useWelcomeMotion } from "../welcomeMotion";
import { sharedDestination } from "../sharedLink";
import "./welcome.css";

type OptionSnapshot = { directions: Option[] } | { message: string };

type CompanySnapshot = CompanySearch | { message: string };

const placeholderCompanies = Array.from({ length: 8 }, (_, index) => ({
  id: `company-${index + 1}`,
  name: `Компания ${index + 1}`,
  roles: [],
}));

export function WelcomePage() {
  const {
    ref: welcomeRef,
    stopped: motionStopped,
    reduced: reduceMotion,
    toggleMotion,
  } = useWelcomeMotion();
  const navigate = useNavigate();
  const location = useLocation();
  const next = sharedDestination(new URLSearchParams(location.search).get("next"));
  const { createProfile } = useProfile();
  const [options, setOptions] = useState<OptionSnapshot | null>(null);
  const [companies, setCompanies] = useState<CompanySnapshot | null>(null);
  const [name, setName] = useState("");
  const [directionId, setDirectionId] = useState("");
  const [companyId, setCompanyId] = useState("");
  const [picked, setPicked] = useState<CompanyHit | null>(null);
  const [message, setMessage] = useState("");
  const [pending, setPending] = useState(false);

  useEffect(() => {
    let active = true;
    fetchOptions()
      .then((next) => {
        if (!active) return;
        setOptions(next);
      })
      .catch((reason: unknown) => {
        if (!active) return;
        setOptions({
          message: reason instanceof ApiError ? reason.message : copy.optionsMissing,
        });
      });
    fetchCompanies("")
      .then((next) => {
        if (active) setCompanies(next);
      })
      .catch((reason: unknown) => {
        if (!active) return;
        setCompanies({
          message: reason instanceof ApiError ? reason.message : copy.companiesMissing,
        });
      });
    return () => {
      active = false;
    };
  }, []);

  const directions = options && "directions" in options ? options.directions : [];
  const catalog = companies && "ready" in companies ? companies : null;
  const companyOptions = catalog?.ready ? catalog.companies : placeholderCompanies;
  const selected =
    catalog?.companies.find((company) => company.id === companyId) ??
    (picked?.id === companyId ? picked : null);
  const canCreate =
    name.trim().length > 0 && companyId.length > 0 && directionId.length > 0 && !pending;

  function onStart() {
    const target = document.getElementById("user-settings");
    if (!target) return;
    const reduce =
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    target.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "start" });
  }

  async function onCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canCreate) return;
    setPending(true);
    setMessage("");
    try {
      const picked = companyOptions.find((company) => company.id === companyId) ?? null;
      await createProfile({
        name: name.trim(),
        directionId,
        companyId: catalog?.ready ? companyId || null : null,
        companyName: catalog?.ready ? null : (picked?.name ?? null),
      });
      navigate(next ?? "/business");
    } catch (reason: unknown) {
      setMessage(reason instanceof ApiError ? reason.message : copy.profileCreateFailed);
      setPending(false);
    }
  }

  return (
    <div className="welcome" ref={welcomeRef}>
      <WelcomeBackdrop />
      <div className="welcome-brand">
        <span className="welcome-brand-mark" aria-hidden="true">
          А
        </span>
        <span>{copy.bankMark}</span>
        <span className="welcome-brand-product">{copy.brandName}</span>
        <button
          className="welcome-motion-toggle"
          type="button"
          onClick={toggleMotion}
          disabled={reduceMotion}
          aria-pressed={motionStopped}
          aria-label={
            reduceMotion
              ? copy.welcomeMotionReduced
              : motionStopped
                ? copy.welcomeMotionPlay
                : copy.welcomeMotionPause
          }
          title={
            reduceMotion
              ? copy.welcomeMotionReduced
              : motionStopped
                ? copy.welcomeMotionPlay
                : copy.welcomeMotionPause
          }
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <circle cx="12" cy="12" r="9" fill="none" stroke="currentColor" />
            <path
              d={motionStopped ? "M10 8L16 12L10 16Z" : "M9 8H11V16H9ZM13 8H15V16H13Z"}
              fill="currentColor"
            />
          </svg>
        </button>
      </div>
      <section className="welcome-hero" aria-labelledby="welcome-title">
        <div className="welcome-intro">
          <p className="welcome-badge">{copy.welcomeBadge}</p>
          <h1 id="welcome-title">{copy.welcomeTitle}</h1>
          <p className="lede">{copy.welcomeLede}</p>
          <p className="welcome-hackathon">
            {copy.welcomeHackathon}{" "}
            <a className="welcome-team-link" href="#team">
              {copy.welcomeTeamLink}
              <span aria-hidden="true"> ↘</span>
            </a>
          </p>
          <Button type="button" view="primary" size={48} onClick={onStart}>
            {copy.welcomeStart}
          </Button>
          <p className="welcome-note">{copy.welcomeNote}</p>
        </div>
        <WelcomeVisual />
      </section>
      <WelcomeTicker />
      <section className="welcome-settings" id="user-settings" aria-labelledby="settings-title">
        <WelcomeVisual profile />
        <div className="welcome-settings-intro">
          <p className="welcome-eyebrow">{copy.welcomeSettingsEyebrow}</p>
          <h2 id="settings-title">{copy.welcomeSettingsTitle}</h2>
          <p className="lede">{copy.welcomeSettingsLede}</p>
        </div>
        <form className="welcome-panel" onSubmit={onCreate} aria-labelledby="settings-title">
          <Input
            block
            label={copy.profileName}
            size={56}
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
          <CompanyField
            options={companyOptions}
            remote={catalog?.ready === true}
            value={companyId}
            onChange={setCompanyId}
            onPick={setPicked}
          />
          {companies && "message" in companies ? (
            <p className="form-error" role="alert">
              {companies.message}
            </p>
          ) : null}
          {selected ? (
            <p className="hint">
              {selected.roles.length > 0
                ? copy.companyRoles(selected.roles.map((role) => role.name).join(", "))
                : copy.companyRolesMissing}
            </p>
          ) : null}
          <DirectionField options={directions} value={directionId} onChange={setDirectionId} />
          {options && "message" in options ? (
            <p className="form-error" role="alert">
              {options.message}
            </p>
          ) : null}
          {message ? (
            <p className="form-error" role="alert">
              {message}
            </p>
          ) : null}
          <Button type="submit" view="primary" size={56} block disabled={!canCreate}>
            {pending ? copy.profilePreparing : copy.profileCreate}
          </Button>
        </form>
      </section>
      <WelcomeTeam />
    </div>
  );
}

function DirectionField({
  options,
  value,
  onChange,
}: {
  options: Option[];
  value: string;
  onChange: (id: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const selected = options.find((option) => option.id === value);

  return (
    <div className="company-picker">
      <span id="direction-label">{copy.profileDirection}</span>
      <button
        className="direction-picker"
        type="button"
        aria-labelledby="direction-label"
        aria-expanded={open}
        aria-controls="direction-options"
        onClick={() => setOpen((current) => !current)}
        onBlur={() => {
          window.setTimeout(() => setOpen(false), 150);
        }}
      >
        <span className={selected ? undefined : "picker-placeholder"}>
          {selected?.name ?? copy.directionPlaceholder}
        </span>
        <ChevronDown />
      </button>
      {open ? (
        <ul id="direction-options" role="listbox">
          {options.map((option) => (
            <li key={option.id}>
              <button
                type="button"
                role="option"
                aria-selected={option.id === value}
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => {
                  onChange(option.id);
                  setOpen(false);
                }}
              >
                {option.name}
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

function ChevronDown() {
  return (
    <svg className="direction-chevron" viewBox="0 0 16 16" aria-hidden="true">
      <path
        d="M3.5 6L8 10.5 12.5 6"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

function CompanyField({
  options,
  remote = false,
  value,
  onChange,
  onPick,
}: {
  options: CompanyHit[];
  remote?: boolean;
  value: string;
  onChange: (id: string) => void;
  onPick?: (company: CompanyHit) => void;
}) {
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState<
    { query: string; companies: CompanyHit[]; error: boolean } | undefined
  >();
  const needle = query.trim().toLocaleLowerCase("ru");
  const searching = remote && open && !value && !!query && search?.query !== query;
  const failed = remote && search?.query === query && search.error;
  const visible = remote
    ? search?.query === query
      ? search.companies
      : value
        ? (search?.companies ?? options)
        : query
          ? []
          : options
    : options.filter((company) =>
        `${company.id} ${company.name}`.toLocaleLowerCase("ru").includes(needle),
      );
  const choices = visible;

  useEffect(() => {
    if (!remote || !open || value) return;
    const controller = new AbortController();
    const handle = window.setTimeout(() => {
      void fetchCompanies(query, controller.signal)
        .then((next) => {
          if (!controller.signal.aborted) {
            setSearch({ query, companies: next.ready ? next.companies : [], error: !next.ready });
          }
        })
        .catch(() => {
          if (!controller.signal.aborted) setSearch({ query, companies: [], error: true });
        });
    }, 200);
    return () => {
      window.clearTimeout(handle);
      controller.abort();
    };
  }, [query, remote, open, value]);

  function choose(company: CompanyHit) {
    setQuery(companyTitle(company.name, company.id) || company.name);
    onChange(company.id);
    onPick?.(company);
    setOpen(false);
  }

  return (
    <div className="company-picker">
      <label>
        {copy.companyLabel}
        <span className="picker-field">
          <input
            role="combobox"
            aria-expanded={open}
            aria-controls="company-options"
            aria-autocomplete="list"
            aria-busy={searching}
            value={query}
            placeholder={copy.profileNoCompany}
            onFocus={() => setOpen(true)}
            onChange={(event) => {
              const next = event.target.value;
              setQuery(next);
              setOpen(true);
              const exact = choices.find(
                (company) =>
                  company.name.toLocaleLowerCase("ru") === next.trim().toLocaleLowerCase("ru"),
              );
              onChange(exact?.id ?? "");
            }}
            onBlur={() => {
              window.setTimeout(() => setOpen(false), 150);
            }}
          />
          <ChevronDown />
        </span>
      </label>
      {open ? (
        <ul id="company-options" role="listbox">
          {searching ? (
            <li role="status">{copy.companiesLoading}</li>
          ) : failed ? (
            <li role="alert">{copy.companiesMissing}</li>
          ) : visible.length === 0 ? (
            <li>{copy.companyEmpty}</li>
          ) : (
            visible.map((company) => (
              <li key={company.id}>
                <button
                  type="button"
                  role="option"
                  aria-selected={company.id === value}
                  onMouseDown={(event) => event.preventDefault()}
                  onClick={() => choose(company)}
                >
                  {companyChoiceLabel(company.id, company.name)}
                </button>
              </li>
            ))
          )}
        </ul>
      ) : null}
    </div>
  );
}
