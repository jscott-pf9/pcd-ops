// Light, dark or the OS setting. The choice is saved to the user's account (Preferences, the user
// menu) so it follows them to any browser, and mirrored to localStorage so the pre-paint script in
// index.html applies it before React loads, and the login page matches.
import { useSyncExternalStore } from "react";
import { apiFetch } from "./api/client";

export type ThemeChoice = "system" | "light" | "dark";
export const THEME_CHOICES: { id: ThemeChoice; label: string; hint: string }[] = [
  { id: "system", label: "System", hint: "Follow your computer's light or dark setting" },
  { id: "light", label: "Light", hint: "Always light" },
  { id: "dark", label: "Dark", hint: "Always dark" },
];

const KEY = "pcd-ops-theme";
const mq = typeof window !== "undefined" && window.matchMedia
  ? window.matchMedia("(prefers-color-scheme: dark)") : null;
const listeners = new Set<() => void>();

function stored(): ThemeChoice {
  try {
    const v = localStorage.getItem(KEY);
    return v === "light" || v === "dark" ? v : "system";
  } catch {
    return "system";
  }
}

let choice: ThemeChoice = stored();

export const isThemeChoice = (v: unknown): v is ThemeChoice => v === "system" || v === "light" || v === "dark";

/** What a choice shows now: "system" follows the OS. */
export const resolveTheme = (c: ThemeChoice, osDark = !!mq?.matches): "light" | "dark" =>
  c === "system" ? (osDark ? "dark" : "light") : c;

/** Apply a choice in this browser (no save). */
export function applyTheme(c: ThemeChoice) {
  choice = c;
  try {
    if (c === "system") localStorage.removeItem(KEY); else localStorage.setItem(KEY, c);
  } catch { /* private mode: this page only */ }
  document.documentElement.setAttribute("data-theme", resolveTheme(c));
  listeners.forEach(l => l());
}

/** Apply a choice and save it to the signed-in user's account. */
export async function saveTheme(c: ThemeChoice) {
  applyTheme(c);
  await apiFetch("/preferences", { method: "PUT", body: JSON.stringify({ theme: c }) });
}

// "System": keep following the OS while the page is open.
mq?.addEventListener("change", () => { if (choice === "system") applyTheme("system"); });

/** The current choice, re-rendering when it changes. */
export function useThemeChoice(): ThemeChoice {
  return useSyncExternalStore(l => { listeners.add(l); return () => listeners.delete(l); }, () => choice);
}
