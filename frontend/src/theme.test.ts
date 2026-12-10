import { describe, expect, it } from "vitest";
import { isThemeChoice, resolveTheme } from "./theme";

describe("theme", () => {
  it("system follows the OS; light and dark don't", () => {
    expect(resolveTheme("system", true)).toBe("dark");
    expect(resolveTheme("system", false)).toBe("light");
    expect(resolveTheme("light", true)).toBe("light");
    expect(resolveTheme("dark", false)).toBe("dark");
  });
  it("accepts only the three choices from the server", () => {
    expect(["system", "light", "dark"].every(isThemeChoice)).toBe(true);
    expect(isThemeChoice("neon")).toBe(false);
    expect(isThemeChoice(undefined)).toBe(false);
  });
});
