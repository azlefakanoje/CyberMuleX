import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { useApi } from "./useApi";

describe("useApi", () => {
  it("loads data, then reloads on demand", async () => {
    let n = 0;
    const fetcher = vi.fn(async () => ++n);
    const { result } = renderHook(() => useApi(fetcher, []));
    expect(result.current.loading).toBe(true);
    await waitFor(() => expect(result.current.data).toBe(1));
    expect(result.current.loading).toBe(false);
    act(() => result.current.reload());
    await waitFor(() => expect(result.current.data).toBe(2));
  });

  it("exposes errors", async () => {
    const failure = new Error("nope");
    const { result } = renderHook(() => useApi(() => Promise.reject(failure), []));
    await waitFor(() => expect(result.current.error).toBe(failure));
    expect(result.current.loading).toBe(false);
    expect(result.current.data).toBeNull();
  });

  it("aborts the previous request and ignores its result when deps change", async () => {
    const signals: AbortSignal[] = [];
    const resolvers: ((v: string) => void)[] = [];
    const fetcher = (signal: AbortSignal) => {
      signals.push(signal);
      return new Promise<string>((resolve) => resolvers.push(resolve));
    };
    const { result, rerender } = renderHook(({ id }) => useApi(fetcher, [id]), { initialProps: { id: "A" } });
    rerender({ id: "B" });
    expect(signals[0]!.aborted).toBe(true);
    act(() => resolvers[0]!("stale A"));
    act(() => resolvers[1]!("fresh B"));
    await waitFor(() => expect(result.current.data).toBe("fresh B"));
  });
});
