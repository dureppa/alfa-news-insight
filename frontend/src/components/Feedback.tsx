import { FormEvent, useState } from "react";
import { ApiError, sendFeedback } from "../api";
import { copy } from "../copy";

export function Feedback({ insightId }: { insightId: string }) {
  const [comment, setComment] = useState("");
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(useful: boolean) {
    setError(null);
    try {
      await sendFeedback(insightId, useful, comment);
      setDone(true);
    } catch (reason: unknown) {
      setError(reason instanceof ApiError ? reason.message : copy.feedbackFailed);
    }
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault();
  }

  return (
    <section className="feedback rise">
      <h2>{copy.feedbackTitle}</h2>
      {done ? (
        <p className="lede">{copy.feedbackThanks}</p>
      ) : (
        <form onSubmit={onSubmit}>
          <p className="lede">{copy.feedbackLede}</p>
          {error ? (
            <p className="form-error" role="alert">
              {error}
            </p>
          ) : null}
          <label>
            {copy.feedbackComment}
            <textarea value={comment} onChange={(event) => setComment(event.target.value)} />
          </label>
          <div className="feedback-actions">
            <button type="button" onClick={() => void submit(true)}>
              {copy.feedbackUseful}
            </button>
            <button className="ghost" type="button" onClick={() => void submit(false)}>
              {copy.feedbackNotUseful}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
