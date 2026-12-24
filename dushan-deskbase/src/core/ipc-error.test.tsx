import { render, renderHook, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { toast } from "@/kit";
import { i18n } from "./i18n";
import "./core.test-support";
import { formatIpcErrorMessage, IpcErrorMessage } from "./ipc-error";
import { useIpcErrorToast } from "./use-ipc-toast";

it("renders a translated public error and trace ID without arbitrary error fields", () => {
  const error = {
    code: "app.data.version_conflict",
    params: {},
    traceId: "visible-trace",
    source: "private-source-sentinel",
  };
  render(<IpcErrorMessage error={error} />);
  const alert = screen.getByRole("alert");
  expect(alert.textContent).toContain(i18n.t(`errors.${error.code}`));
  expect(alert.textContent).toContain("visible-trace");
  expect(alert.textContent).not.toContain(error.source);
});
it("uses the same translated error and trace ID in toasts", () => {
  const show = vi.spyOn(toast, "error").mockImplementation(() => "test-toast");
  const { result } = renderHook(useIpcErrorToast);
  const error = {
    code: "app.data.version_conflict",
    params: {},
    traceId: "toast-trace",
  };
  result.current(error);
  expect(show).toHaveBeenCalledWith(i18n.t(`errors.${error.code}`), {
    description: i18n.t("error.traceId", { traceId: error.traceId }),
  });
});

it("ignores upstream serverMessage and serverErrorFields in alert and toast", () => {
  const error = {
    code: "backend.server.error",
    params: {
      serverCode: "422",
      serverMessage: "SYNTHETIC_SERVER_MESSAGE",
      serverErrorFields: JSON.stringify([
        { field: "username", message: "SYNTHETIC_FIELD_ERROR" },
      ]),
    },
    traceId: "validation-trace",
  };
  const expected = i18n.t(`errors.${error.code}`);
  expect(formatIpcErrorMessage(error, i18n.t)).toBe(expected);

  render(<IpcErrorMessage error={error} />);
  const alert = screen.getByRole("alert");
  expect(alert.textContent).toContain(expected);
  expect(alert.textContent).toContain("validation-trace");
  expect(alert.textContent).not.toContain("SYNTHETIC_SERVER_MESSAGE");
  expect(alert.textContent).not.toContain("SYNTHETIC_FIELD_ERROR");

  const show = vi.spyOn(toast, "error").mockImplementation(() => "test-toast");
  const { result } = renderHook(useIpcErrorToast);
  result.current(error);
  expect(show).toHaveBeenCalledWith(expected, {
    description: i18n.t("error.traceId", { traceId: error.traceId }),
  });
});
