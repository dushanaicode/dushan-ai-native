import { onlineManager, type QueryClient } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { createQueryClient } from "./query-client";

const clients: QueryClient[] = [];
let wasOnline = true;

function createTrackedClient(
  options?: Parameters<typeof createQueryClient>[0],
) {
  const client = createQueryClient(options);
  client.mount();
  clients.push(client);
  return client;
}

async function withTimeout<T>(
  promise: Promise<T>,
  label: string,
  timeoutMs = 1000,
): Promise<T> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<never>((_, reject) => {
    timer = setTimeout(
      () => reject(new Error(`${label} did not settle within ${timeoutMs}ms`)),
      timeoutMs,
    );
  });
  try {
    return await Promise.race([promise, timeout]);
  } finally {
    clearTimeout(timer);
  }
}

beforeEach(() => {
  wasOnline = onlineManager.isOnline();
});

afterEach(() => {
  onlineManager.setOnline(wasOnline);
  for (const client of clients) {
    client.unmount();
    client.clear();
  }
  clients.length = 0;
});

it("runs queries without explicit networkMode while offline instead of pausing", async () => {
  onlineManager.setOnline(false);
  expect(onlineManager.isOnline()).toBe(false);
  const client = createTrackedClient();
  const queryKey = ["local", "offline-query"];
  const queryFn = vi.fn(async () => "ok");

  const promise = client.fetchQuery({ queryKey, queryFn });
  const initialFetchStatus = client.getQueryState(queryKey)?.fetchStatus;
  const value = await withTimeout(
    promise,
    `offline query (fetchStatus=${String(initialFetchStatus)})`,
    300,
  );
  expect(initialFetchStatus).not.toBe("paused");
  expect(value).toBe("ok");
  expect(queryFn).toHaveBeenCalledTimes(1);
  expect(client.getQueryState(queryKey)?.status).toBe("success");
  expect(client.getQueryState(queryKey)?.fetchStatus).toBe("idle");
});

it("runs mutations without explicit networkMode while offline instead of pausing", async () => {
  onlineManager.setOnline(false);
  expect(onlineManager.isOnline()).toBe(false);
  const client = createTrackedClient();
  const mutationFn = vi.fn(async (input: string) => `done:${input}`);
  const mutation = client.getMutationCache().build(client, { mutationFn });

  const promise = mutation.execute("item");
  const initiallyPaused = mutation.state.isPaused;
  const value = await withTimeout(
    promise,
    `offline mutation (isPaused=${String(initiallyPaused)})`,
    300,
  );
  expect(initiallyPaused).toBe(false);
  expect(value).toBe("done:item");
  expect(mutationFn).toHaveBeenCalledTimes(1);
  expect(mutation.state.status).toBe("success");
  expect(mutation.state.isPaused).toBe(false);
});

it("allows caller defaultOptions to override networkMode while preserving defaults on partial overrides", async () => {
  onlineManager.setOnline(false);
  expect(onlineManager.isOnline()).toBe(false);

  const partialClient = createTrackedClient({
    defaultOptions: {
      queries: { gcTime: 0 },
      mutations: { gcTime: 0 },
    },
  });
  expect(partialClient.getDefaultOptions().queries).toMatchObject({
    retry: false,
    networkMode: "always",
    gcTime: 0,
  });
  expect(partialClient.getDefaultOptions().mutations).toMatchObject({
    networkMode: "always",
    gcTime: 0,
  });

  const onlineOnlyClient = createTrackedClient({
    defaultOptions: {
      queries: { networkMode: "online" },
      mutations: { networkMode: "online" },
    },
  });
  const queryKey = ["remote", "online-only-query"];
  const queryFn = vi.fn(async () => "online-ok");
  const queryPromise = onlineOnlyClient.fetchQuery({ queryKey, queryFn });
  expect(onlineOnlyClient.getQueryState(queryKey)?.fetchStatus).toBe("paused");
  expect(queryFn).not.toHaveBeenCalled();

  const mutationFn = vi.fn(async () => "online-mutated");
  const mutation = onlineOnlyClient
    .getMutationCache()
    .build(onlineOnlyClient, { mutationFn });
  const mutationPromise = mutation.execute(undefined);
  expect(mutation.state.isPaused).toBe(true);
  expect(mutationFn).not.toHaveBeenCalled();

  onlineManager.setOnline(true);
  await withTimeout(
    onlineOnlyClient.resumePausedMutations(),
    "resume paused mutations",
  );
  expect(await withTimeout(queryPromise, "resumed query")).toBe("online-ok");
  expect(await withTimeout(mutationPromise, "resumed mutation")).toBe(
    "online-mutated",
  );
  expect(queryFn).toHaveBeenCalledTimes(1);
  expect(mutationFn).toHaveBeenCalledTimes(1);
});
