import type { ReactNode } from "react";
import { ErrorState } from "../../components/ui/ErrorState";
import { LoadingState } from "../../components/ui/LoadingState";
import type { ApiState } from "../../hooks/useApi";

export interface AsyncBodyProps<T> {
  state: ApiState<T>;
  /** Noun used in the loading and error messages, e.g. "risk breakdown". */
  subject: string;
  /** Rendered once data has loaded. */
  children: (data: T) => ReactNode;
  /** Optional replacement for the generic error state (e.g. a 404 meaning "not generated"). */
  renderError?: (error: unknown, retry: () => void) => ReactNode | null;
}

/** Loading → error (with retry) → content, for one independently loaded section of the case page. */
export function AsyncBody<T>({ state, subject, children, renderError }: AsyncBodyProps<T>) {
  const { data, error, loading, reload } = state;
  if (error) {
    const custom = renderError?.(error, reload);
    if (custom) return <>{custom}</>;
    return <ErrorState error={error} title={`The ${subject} could not be loaded`} onRetry={reload} />;
  }
  if (data === null) {
    return loading ? <LoadingState label={`Loading ${subject}…`} /> : null;
  }
  return <>{children(data)}</>;
}
