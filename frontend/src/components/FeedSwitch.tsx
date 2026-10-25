import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import type { FeedMode } from "../api";
import { copy } from "../copy";

export function FeedSwitch() {
  const [params] = useSearchParams();
  const location = useLocation();
  const navigate = useNavigate();
  const mode: FeedMode = params.get("feed") === "latest" ? "latest" : "relevant";
  const onHome = location.pathname === "/home";

  function choose(next: FeedMode) {
    navigate(next === "latest" ? "/home?feed=latest" : "/home");
  }

  return (
    <div className="feed-switch" role="group" aria-label={copy.feedSwitch}>
      <button
        type="button"
        className="feed-switch-option"
        aria-pressed={onHome && mode === "relevant"}
        onClick={() => choose("relevant")}
      >
        {copy.feedRelevant}
      </button>
      <button
        type="button"
        className="feed-switch-option"
        aria-pressed={onHome && mode === "latest"}
        onClick={() => choose("latest")}
      >
        {copy.feedLatest}
      </button>
    </div>
  );
}
