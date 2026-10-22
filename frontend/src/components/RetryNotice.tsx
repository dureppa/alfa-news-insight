import { copy } from "../copy";

export function RetryNotice({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="form-error retry-alert" role="alert">
      <p>{message}</p>
      <button type="button" onClick={onRetry}>
        {copy.retry}
      </button>
    </div>
  );
}
