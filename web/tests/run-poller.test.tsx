// @vitest-environment jsdom
import {
  onlineManager,
  QueryClient,
  QueryClientProvider,
} from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ApiError } from "../src/api/errors";
import { useRunPoller } from "../src/shared/useRunPoller";

it("backs off failed reads, pauses when hidden or offline, and wakes for both events", async () => {
  vi.useFakeTimers();
  const client = new QueryClient();
  const visibility = vi
    .spyOn(document, "visibilityState", "get")
    .mockReturnValue("visible");
  const read = vi
    .fn()
    .mockRejectedValue(new ApiError(503, "unavailable", "Unavailable"));
  const run = { status: "running", created_at: new Date().toISOString() };
  const advance = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
  const show = (state: DocumentVisibilityState) =>
    act(() => {
      visibility.mockReturnValue(state);
      document.dispatchEvent(new Event("visibilitychange"));
    });
  const observer = renderHook(
    () => useRunPoller({ queryKey: ["run"], queryFn: read, enabled: true }),
    {
      wrapper: ({ children }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
    },
  );
  try {
    await advance(1499);
    expect(read).toHaveBeenCalledTimes(1);
    await advance(1);
    expect(read).toHaveBeenCalledTimes(2);
    await advance(2999);
    expect(read).toHaveBeenCalledTimes(2);
    await advance(1);
    expect(read).toHaveBeenCalledTimes(3);
    show("hidden");
    await advance(60_000);
    expect(read).toHaveBeenCalledTimes(3);
    read.mockResolvedValueOnce(run);
    show("visible");
    await advance(1);
    expect(read).toHaveBeenCalledTimes(4);
    act(() => onlineManager.setOnline(false));
    await advance(60_000);
    expect(read).toHaveBeenCalledTimes(4);
    read.mockResolvedValueOnce({ ...run, status: "succeeded" });
    act(() => onlineManager.setOnline(true));
    await advance(1);
    expect(read).toHaveBeenCalledTimes(5);
    await advance(60_000);
    expect(read).toHaveBeenCalledTimes(5);
  } finally {
    observer.unmount();
    client.clear();
    onlineManager.setOnline(true);
    visibility.mockRestore();
    vi.useRealTimers();
  }
});
