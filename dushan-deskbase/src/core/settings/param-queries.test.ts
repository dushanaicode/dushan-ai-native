import { onlineManager } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";
import {
  mockAppIpc,
  paramEntries,
  queryWrapper,
} from "@/core/core.test-support";
import { sortParams, useParamList } from "./param-queries";

afterEach(() => {
  onlineManager.setOnline(true);
});

test("parameter ordering uses ASCII group, order and key", () => {
  const rows = [
    { group: "a.z", order: 0, key: "a.a" },
    { group: "a-z", order: 1, key: "a.z" },
    { group: "a-z", order: 1, key: "a-z" },
    { group: "a-z", order: 0, key: "a.zz" },
  ].map((item) => ({ ...paramEntries[0], ...item }));
  expect(sortParams(rows).map((row) => row.key)).toEqual([
    "a.zz",
    "a-z",
    "a.z",
    "a.a",
  ]);
  expect(rows[0].group).toBe("a.z");
});

test("parameter list query completes while the browser reports offline", async () => {
  const calls = mockAppIpc();
  onlineManager.setOnline(false);
  expect(onlineManager.isOnline()).toBe(false);
  const { wrapper } = queryWrapper();
  const { result } = renderHook(() => useParamList("user-1", false), {
    wrapper,
  });
  await waitFor(() => expect(result.current.isSuccess).toBe(true), {
    timeout: 1000,
  });
  expect(result.current.fetchStatus).toBe("idle");
  expect(result.current.data).toEqual(paramEntries);
  expect(
    calls.mock.calls.filter(([command]) => command === "app_setting_list"),
  ).toHaveLength(1);
});
