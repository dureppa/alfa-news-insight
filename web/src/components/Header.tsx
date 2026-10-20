import { Link } from "react-router-dom";
import { useAuth } from "../auth";

export function Header() {
  const { user, logout } = useAuth();
  if (!user) return null;

  return (
    <header className="topbar">
      <Link className="brand" to="/home">
        <span>Альфа</span> News Insight
      </Link>
      <div className="who">
        <strong>{user.name}</strong>
        <span>
          {user.teamName} · {user.directionName}
        </span>
      </div>
      <button className="ghost" type="button" onClick={() => void logout()}>
        Выйти
      </button>
    </header>
  );
}
