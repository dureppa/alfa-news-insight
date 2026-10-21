import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError, fetchMe, fetchOptions, updateProfile } from "../api";
import { useAuth } from "../auth";
import { copy } from "../copy";
import type { Option } from "../types";

export function Header() {
  const { user, setUser, logout } = useAuth();
  const [options, setOptions] = useState<{ teams: Option[]; directions: Option[] }>({
    teams: [],
    directions: [],
  });
  const [draft, setDraft] = useState<{ teamId: string; directionId: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    fetchOptions()
      .then((next) => {
        if (active) setOptions(next);
      })
      .catch(() => {
        if (active) setOptions({ teams: [], directions: [] });
      });
    return () => {
      active = false;
    };
  }, []);

  if (!user) return null;

  const teams =
    options.teams.length > 0 ? options.teams : [{ id: user.teamId, name: user.teamName }];
  const directions =
    options.directions.length > 0
      ? options.directions
      : [{ id: user.directionId, name: user.directionName }];
  const teamId = draft?.teamId ?? user.teamId;
  const directionId = draft?.directionId ?? user.directionId;

  async function save(nextTeamId: string, nextDirectionId: string) {
    setDraft({ teamId: nextTeamId, directionId: nextDirectionId });
    setSaving(true);
    setError(null);
    try {
      await updateProfile({ teamId: nextTeamId, directionId: nextDirectionId });
      const next = await fetchMe();
      if (!next) {
        setUser(null);
        return;
      }
      setDraft(null);
      setUser(next);
    } catch (reason: unknown) {
      setDraft(null);
      setError(reason instanceof ApiError ? reason.message : copy.profileFailed);
    } finally {
      setSaving(false);
    }
  }

  return (
    <header className="topbar">
      <Link className="brand" to="/home">
        <span>{copy.brandMark}</span> {copy.brandName}
      </Link>
      <div className="who">
        <strong>{user.name}</strong>
        <form className="profile-switch" onSubmit={(event) => event.preventDefault()}>
          <label>
            {copy.profileTeam}
            <select
              value={teamId}
              disabled={saving}
              onChange={(event) => void save(event.target.value, directionId)}
            >
              {teams.map((option) => (
                <option key={option.id} value={option.id}>
                  {option.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            {copy.profileDirection}
            <select
              value={directionId}
              disabled={saving}
              onChange={(event) => void save(teamId, event.target.value)}
            >
              {directions.map((option) => (
                <option key={option.id} value={option.id}>
                  {option.name}
                </option>
              ))}
            </select>
          </label>
          {error ? (
            <p className="form-error" role="alert">
              {error}
            </p>
          ) : null}
        </form>
      </div>
      <button className="ghost" type="button" onClick={() => void logout()}>
        {copy.logout}
      </button>
    </header>
  );
}
