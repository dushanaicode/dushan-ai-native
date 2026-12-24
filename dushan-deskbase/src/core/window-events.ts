import type { WindowEvent } from "@/lib/generated/WindowEvent";

type Payloads = {
  "deskbase:edit-close": Extract<WindowEvent, { type: "close_edit" }>;
  "deskbase:window-moved": Extract<WindowEvent, { type: "moved" }>;
  "deskbase:files-changed": Extract<WindowEvent, { type: "files_changed" }>;
};

declare global {
  interface WindowEventMap {
    "deskbase:edit-close": CustomEvent<Payloads["deskbase:edit-close"]>;
    "deskbase:window-moved": CustomEvent<Payloads["deskbase:window-moved"]>;
    "deskbase:files-changed": CustomEvent<Payloads["deskbase:files-changed"]>;
  }
}

/** Returns true when a listener synchronously claims the event with preventDefault. */
export function emitWindowEvent<K extends keyof Payloads>(
  type: K,
  detail: Payloads[K],
) {
  return !window.dispatchEvent(
    new CustomEvent(type, { detail, cancelable: true }),
  );
}

export function onWindowEvent<K extends keyof Payloads>(
  type: K,
  listener: (event: WindowEventMap[K]) => void,
) {
  window.addEventListener(type, listener);
  return () => window.removeEventListener(type, listener);
}
