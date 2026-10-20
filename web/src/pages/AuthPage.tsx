import { FormEvent, useEffect, useState } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { ApiError, fetchOptions, login, register } from "../api";
import { useAuth } from "../auth";
import type { Option } from "../types";

type Mode = "login" | "register";

export function AuthPage({ mode }: { mode: Mode }) {
  const { user, loading, setUser } = useAuth();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const [teams, setTeams] = useState<Option[]>([]);
  const [directions, setDirections] = useState<Option[]>([]);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [teamId, setTeamId] = useState("");
  const [directionId, setDirectionId] = useState("");

  useEffect(() => {
    if (mode !== "register") return;
    fetchOptions()
      .then((options) => {
        setTeams(options.teams);
        setDirections(options.directions);
      })
      .catch((reason: unknown) => {
        setError(reason instanceof ApiError ? reason.message : "Списки команд не загрузились.");
      });
  }, [mode]);

  if (!loading && user) {
    return <Navigate to="/home" replace />;
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    try {
      const next =
        mode === "login"
          ? await login(email, password)
          : await register({ name, email, password, teamId, directionId });
      setUser(next);
      navigate("/home");
    } catch (reason: unknown) {
      setError(reason instanceof ApiError ? reason.message : "Не удалось отправить форму.");
    }
  }

  return (
    <main className="auth-screen">
      <section className="auth-card rise">
        <p className="brand">
          <span>Альфа</span> News Insight
        </p>
        <h1>Аналитика для вашего бизнеса</h1>
        <p className="lede">Демонстрационный вход. Команда и направление сохраняются в сессии и попадают в текст карточек.</p>
        <div className="tabs">
          <Link to="/login" aria-current={mode === "login" ? "page" : undefined}>
            Вход
          </Link>
          <Link to="/register" aria-current={mode === "register" ? "page" : undefined}>
            Регистрация
          </Link>
        </div>
        {error ? <p className="form-error" role="alert">{error}</p> : null}
        <form onSubmit={(event) => void onSubmit(event)}>
          {mode === "register" ? (
            <label>
              Имя
              <input value={name} onChange={(event) => setName(event.target.value)} autoComplete="name" required />
            </label>
          ) : null}
          <label>
            Почта
            <input
              type="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              autoComplete="username"
              required
            />
          </label>
          <label>
            Пароль
            <input
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              autoComplete={mode === "login" ? "current-password" : "new-password"}
              minLength={mode === "register" ? 6 : undefined}
              required
            />
          </label>
          {mode === "register" ? (
            <>
              <label>
                Команда
                <select value={teamId} onChange={(event) => setTeamId(event.target.value)} required>
                  <option value="" disabled>
                    Выберите команду
                  </option>
                  {teams.map((team) => (
                    <option key={team.id} value={team.id}>
                      {team.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Направление
                <select value={directionId} onChange={(event) => setDirectionId(event.target.value)} required>
                  <option value="" disabled>
                    Выберите направление
                  </option>
                  {directions.map((direction) => (
                    <option key={direction.id} value={direction.id}>
                      {direction.name}
                    </option>
                  ))}
                </select>
              </label>
            </>
          ) : null}
          <button type="submit">{mode === "login" ? "Войти" : "Создать аккаунт"}</button>
        </form>
      </section>
    </main>
  );
}
