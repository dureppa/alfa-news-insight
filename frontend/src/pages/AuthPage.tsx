import { FormEvent, useEffect, useRef, useState } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { ApiError, fetchOptions, login, register } from "../api";
import { useAuth } from "../auth";
import { copy } from "../copy";
import type { Option } from "../types";

type Mode = "login" | "register";
type Values = Record<"name" | "email" | "password" | "teamId" | "directionId", string>;

const emptyValues: Values = { name: "", email: "", password: "", teamId: "", directionId: "" };

const textFields = [
  { name: "name", label: "Имя", type: "text", autoComplete: "name", registerOnly: true },
  { name: "email", label: "Почта", type: "email", autoComplete: "username", registerOnly: false },
  {
    name: "password",
    label: "Пароль",
    type: "password",
    autoComplete: "current-password",
    registerOnly: false,
  },
] as const;

const selectFields = [
  { name: "teamId", label: "Команда", placeholder: "Выберите команду", optionsKey: "teams" },
  {
    name: "directionId",
    label: "Направление",
    placeholder: "Выберите направление",
    optionsKey: "directions",
  },
] as const;

export function AuthPage({ mode }: { mode: Mode }) {
  const { user, loading, setUser } = useAuth();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const [options, setOptions] = useState<{ teams: Option[]; directions: Option[] }>({
    teams: [],
    directions: [],
  });
  const [values, setValues] = useState<Values>(emptyValues);
  const [errorMode, setErrorMode] = useState(mode);
  const modeRef = useRef(mode);

  useEffect(() => {
    modeRef.current = mode;
    if (mode !== "register") return;
    let active = true;
    fetchOptions()
      .then((next) => {
        if (active) setOptions(next);
      })
      .catch((reason: unknown) => {
        if (!active) return;
        setError(reason instanceof ApiError ? reason.message : copy.optionsMissing);
      });
    return () => {
      active = false;
    };
  }, [mode]);

  if (errorMode !== mode) {
    setErrorMode(mode);
    setError(null);
  }

  if (!loading && user) {
    return <Navigate to="/home" replace />;
  }

  function setValue(name: keyof Values, value: string) {
    setValues((current) => ({ ...current, [name]: value }));
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    const submittedMode = mode;
    try {
      const next =
        submittedMode === "login"
          ? await login(values.email, values.password)
          : await register(values);
      setUser(next);
      navigate("/home");
    } catch (reason: unknown) {
      if (modeRef.current !== submittedMode) return;
      setError(reason instanceof ApiError ? reason.message : copy.submitFailed);
    }
  }

  return (
    <main className="auth-screen">
      <section className="auth-card rise">
        <p className="brand">
          <span>{copy.brandMark}</span> {copy.brandName}
        </p>
        <h1>{copy.authTitle}</h1>
        <p className="lede">{copy.authLede}</p>
        <div className="tabs">
          <Link to="/login" aria-current={mode === "login" ? "page" : undefined}>
            {copy.loginTab}
          </Link>
          <Link to="/register" aria-current={mode === "register" ? "page" : undefined}>
            {copy.registerTab}
          </Link>
        </div>
        {error ? (
          <p className="form-error" role="alert">
            {error}
          </p>
        ) : null}
        <form onSubmit={(event) => void onSubmit(event)}>
          {textFields
            .filter((field) => mode === "register" || !field.registerOnly)
            .map((field) => (
              <label key={field.name}>
                {field.label}
                <input
                  type={field.type}
                  value={values[field.name]}
                  autoComplete={
                    mode === "register" && field.name === "password"
                      ? "new-password"
                      : field.autoComplete
                  }
                  minLength={mode === "register" && field.name === "password" ? 6 : undefined}
                  required
                  onChange={(event) => setValue(field.name, event.target.value)}
                />
              </label>
            ))}
          {mode === "register"
            ? selectFields.map((field) => (
                <label key={field.name}>
                  {field.label}
                  <select
                    value={values[field.name]}
                    required
                    onChange={(event) => setValue(field.name, event.target.value)}
                  >
                    <option value="" disabled>
                      {field.placeholder}
                    </option>
                    {options[field.optionsKey].map((option) => (
                      <option key={option.id} value={option.id}>
                        {option.name}
                      </option>
                    ))}
                  </select>
                </label>
              ))
            : null}
          <button type="submit">{mode === "login" ? copy.loginSubmit : copy.registerSubmit}</button>
        </form>
      </section>
    </main>
  );
}
