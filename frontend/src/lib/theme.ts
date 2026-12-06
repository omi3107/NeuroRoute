// Light/dark theme (T-08.09). Pure helpers, tested; App applies the result to <html>.

export type Theme = "light" | "dark";

export const THEME_KEY = "nr.theme";
type Store = Pick<Storage, "getItem" | "setItem">;

/** Saved choice wins; otherwise follow the OS (prefers-color-scheme). */
export function loadTheme(store: Store | undefined, prefersDark: boolean): Theme {
  try {
    const v = store?.getItem(THEME_KEY);
    if (v === "light" || v === "dark") return v;
  } catch {
    /* storage blocked: fall through to the OS default */
  }
  return prefersDark ? "dark" : "light";
}

export function saveTheme(store: Store | undefined, t: Theme): void {
  try {
    store?.setItem(THEME_KEY, t);
  } catch {
    /* private mode / quota: the choice just doesn't persist */
  }
}

/** BoardUI flips its tokens with the `.dark` class on <html>. */
export function applyTheme(root: { classList: DOMTokenList; style: { colorScheme: string } }, t: Theme): void {
  root.classList.toggle("dark", t === "dark");
  root.style.colorScheme = t;
}

export const otherTheme = (t: Theme): Theme => (t === "dark" ? "light" : "dark");
