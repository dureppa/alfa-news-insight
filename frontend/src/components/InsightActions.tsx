import { FormEvent, useState } from "react";
import { ApiError, sendInsightAction } from "../api";
import { copy } from "../copy";

const actions = [
  { id: "contact-manager", label: copy.managerContact },
  { id: "leave-request", label: copy.managerLeave },
  { id: "request-callback", label: copy.managerCallback },
] as const;

export function InsightActions({ insightId }: { insightId: string }) {
  const [comment, setComment] = useState("");
  const [done, setDone] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(actionId: string) {
    setError(null);
    setPending(true);
    try {
      await sendInsightAction(insightId, actionId, comment);
      setDone(true);
    } catch (reason: unknown) {
      setError(reason instanceof ApiError ? reason.message : copy.managerFailed);
    } finally {
      setPending(false);
    }
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault();
  }

  return (
    <section className="manager-request rise">
      <h2>{copy.managerTitle}</h2>
      {done ? (
        <p className="lede">{copy.managerThanks}</p>
      ) : (
        <form onSubmit={onSubmit}>
          <p className="lede">{copy.managerLede}</p>
          {error ? (
            <p className="form-error" role="alert">
              {error}
            </p>
          ) : null}
          <label>
            {copy.managerComment}
            <textarea value={comment} onChange={(event) => setComment(event.target.value)} />
          </label>
          <div className="feedback-actions">
            {actions.map((action) => (
              <button
                key={action.id}
                className="ghost"
                type="button"
                disabled={pending}
                onClick={() => void submit(action.id)}
              >
                {action.label}
              </button>
            ))}
          </div>
        </form>
      )}
    </section>
  );
}
