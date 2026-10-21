import { useEffect, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import cat from "../assets/alfa-cat.png";
import { ApiError, fetchCompanies, fetchOptions } from "../api";
import { copy } from "../copy";
import { useProfile } from "../profile";
import type { CompanySearch, Option } from "../types";

type OptionSnapshot = { directions: Option[] } | { message: string };

type CompanySnapshot = CompanySearch | { message: string };

export function WelcomePage() {
  const navigate = useNavigate();
  const { createProfile } = useProfile();
  const [options, setOptions] = useState<OptionSnapshot | null>(null);
  const [companies, setCompanies] = useState<CompanySnapshot | null>(null);
  const [name, setName] = useState("");
  const [directionId, setDirectionId] = useState("");
  const [companyId, setCompanyId] = useState("");
  const [message, setMessage] = useState("");
  const [pending, setPending] = useState(false);

  useEffect(() => {
    let active = true;
    fetchOptions()
      .then((next) => {
        if (!active) return;
        setOptions(next);
        setDirectionId((current) => current || next.directions[0]?.id || "");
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
  const selected = catalog?.companies.find((company) => company.id === companyId) ?? null;
  const canCreate = name.trim().length > 0 && directionId.length > 0 && !pending;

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
      await createProfile({
        name: name.trim(),
        directionId,
        companyId: companyId || null,
      });
      navigate("/home");
    } catch (reason: unknown) {
      setMessage(reason instanceof ApiError ? reason.message : copy.profileCreateFailed);
      setPending(false);
    }
  }

  return (
    <div className="welcome">
      <section className="welcome-hero">
        <div>
          <h1>{copy.welcomeTitle}</h1>
          <p className="lede">{copy.welcomeLede}</p>
          <button type="button" onClick={onStart}>
            {copy.welcomeStart}
          </button>
        </div>
        <img className="welcome-cat" src={cat} alt="" />
      </section>
      <section className="welcome-settings" id="user-settings">
        <form className="welcome-panel" onSubmit={onCreate}>
          <h2>{copy.welcomeSettingsTitle}</h2>
          <p className="lede">{copy.welcomeSettingsLede}</p>
          <label>
            {copy.profileName}
            <input value={name} onChange={(event) => setName(event.target.value)} />
          </label>
          <label>
            {copy.companyLabel}
            <select
              value={catalog?.ready ? companyId : ""}
              disabled={!catalog?.ready}
              onChange={(event) => setCompanyId(event.target.value)}
            >
              <option value="">{copy.profileNoCompany}</option>
              {catalog?.ready
                ? catalog.companies.map((company) => (
                    <option key={company.id} value={company.id}>
                      {company.name}
                    </option>
                  ))
                : null}
            </select>
          </label>
          {companies && "message" in companies ? (
            <p className="form-error" role="alert">
              {companies.message}
            </p>
          ) : null}
          {catalog && !catalog.ready ? <p className="hint">{copy.companyPending}</p> : null}
          {selected ? (
            <p className="hint">
              {selected.roles.length > 0
                ? copy.companyRoles(selected.roles.map((role) => role.name).join(", "))
                : copy.companyRolesMissing}
            </p>
          ) : null}
          <label>
            {copy.profileDirection}
            <select value={directionId} onChange={(event) => setDirectionId(event.target.value)}>
              {directions.map((option) => (
                <option key={option.id} value={option.id}>
                  {option.name}
                </option>
              ))}
            </select>
          </label>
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
          <button type="submit" disabled={!canCreate}>
            {copy.profileCreate}
          </button>
        </form>
      </section>
    </div>
  );
}
