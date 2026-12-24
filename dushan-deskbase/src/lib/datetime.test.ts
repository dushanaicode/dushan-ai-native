import { describe, expect, it } from "vitest";
import {
  formatDateTime,
  parsePureDate,
  parseServerDateTime,
  requireServerDateTime,
} from "./datetime";

describe("parseServerDateTime 与 formatDateTime", () => {
  it("无偏移 UTC 与带偏移时间按同一时刻解析，在东八区展示一致", () => {
    const inputs = [
      "2026-12-06T10:53:52",
      "2026-12-06 10:53:52",
      "2026-12-06T10:53:52Z",
      "2026-12-06T18:53:52+08:00",
      "2026-12-06T02:53:52-08:00",
    ];
    const expectedMs = Date.UTC(2026, 11, 6, 10, 53, 52);
    const expectedText = new Date(expectedMs).toLocaleString("zh-CN", {
      timeZone: "Asia/Shanghai",
    });

    for (const input of inputs) {
      expect(parseServerDateTime(input)?.getTime()).toBe(expectedMs);
      expect(
        formatDateTime(input, "zh-CN", { timeZone: "Asia/Shanghai" }),
      ).toBe(expectedText);
    }
  });

  it("支持小数秒与 13 位毫秒时间戳，且与本地 UTC 时间基准一致", () => {
    const naiveMs = parseServerDateTime("2026-12-09T21:30:38.250")?.getTime();
    const utcMs = parseServerDateTime("2026-12-09T21:30:38.250Z")?.getTime();
    expect(naiveMs).toBe(utcMs);
    expect(parseServerDateTime(String(utcMs))?.getTime()).toBe(utcMs);
    expect(
      formatDateTime("2026-12-09T21:30:38", "zh-CN", {
        timeZone: "America/Los_Angeles",
      }),
    ).toBe(
      formatDateTime("2026-12-09T21:30:38Z", "zh-CN", {
        timeZone: "America/Los_Angeles",
      }),
    );
  });

  it("跨日转换在东八区向后跨日、西八区向前跨日", () => {
    expect(
      formatDateTime("2026-12-06T18:30:00", "zh-CN", {
        timeZone: "Asia/Shanghai",
      }),
    ).toBe(
      new Date(Date.UTC(2026, 11, 6, 18, 30, 0)).toLocaleString("zh-CN", {
        timeZone: "Asia/Shanghai",
      }),
    );
    expect(
      formatDateTime("2026-12-06T18:30:00", "zh-CN", {
        timeZone: "Asia/Shanghai",
      }),
    ).toContain("12/7");

    const west = formatDateTime("2026-12-06T02:30:00", "zh-CN", {
      timeZone: "America/Los_Angeles",
    });
    expect(west).toBe(
      new Date(Date.UTC(2026, 11, 6, 2, 30, 0)).toLocaleString("zh-CN", {
        timeZone: "America/Los_Angeles",
      }),
    );
    expect(west).toContain("12/5");
  });

  it.each(["UTC", "Asia/Shanghai", "America/Los_Angeles"])(
    "纯日期在 %s 时区下不做时区换算",
    (timeZone) => {
      expect(formatDateTime("2026-12-06", "zh-CN", { timeZone })).toBe(
        "2026-12-06",
      );
    },
  );

  it("拒绝非法日历日期或非法时间并原样返回", () => {
    expect(parseServerDateTime("2026-02-30T10:53:52")).toBeNull();
    expect(parseServerDateTime("2026-12-06T25:00:00")).toBeNull();
    expect(formatDateTime("2026-02-30", "zh-CN")).toBe("2026-02-30");
    expect(
      formatDateTime("2026-02-30T10:53:52", "zh-CN", {
        timeZone: "Asia/Shanghai",
      }),
    ).toBe("2026-02-30T10:53:52");
  });

  it("空值返回 fallback", () => {
    expect(formatDateTime(null, "zh-CN", { fallback: "—" })).toBe("—");
    expect(formatDateTime(undefined, "zh-CN", { fallback: "—" })).toBe("—");
    expect(formatDateTime("   ", "zh-CN", { fallback: "—" })).toBe("—");
    expect(formatDateTime("", "zh-CN")).toBe("");
  });

  it("拒绝自由格式与超界偏移，不再回退原生 Date 解析，纯日期校验日历合法性", () => {
    expect(parseServerDateTime("2026/12/06 10:00:00")).toBeNull();
    expect(parseServerDateTime("Dec 6, 2026 10:00:00")).toBeNull();
    expect(parseServerDateTime("2026-12-06T10:00:00+25:00")).toBeNull();
    expect(parseServerDateTime("2026-12-06T10:00:00+08:60")).toBeNull();
    expect(parsePureDate("2026-12-06")).toBe("2026-12-06");
    expect(parsePureDate("2026-02-30")).toBeNull();
    expect(requireServerDateTime("2026-12-06T10:53:52Z").getTime()).toBe(
      Date.UTC(2026, 11, 6, 10, 53, 52),
    );
    expect(() => requireServerDateTime("2026-02-30T10:53:52Z")).toThrow(
      "Invalid server datetime",
    );
  });
});
