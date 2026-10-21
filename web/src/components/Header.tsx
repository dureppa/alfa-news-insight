import { Link } from "react-router-dom";
import { useAuth } from "../auth";
import { copy } from "../copy";

export function Header() {
  const { user, logout } = useAuth();
  if (!user) return null;

  return (
    <header className="topbar">
      <Link className="brand" to="/home">
        <span>{copy.brandMark}</span> {copy.brandName}
      </Link>
      <div className="who">
        <strong>{user.name}</strong>
        <span>
          {user.teamName} · {user.directionName}
        </span>
      </div>
      <button className="ghost" type="button" onClick={() => void logout()}>
        {copy.logout}
      </button>
    </header>
  );
}
