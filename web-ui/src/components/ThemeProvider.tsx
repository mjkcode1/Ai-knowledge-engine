"use client";

import { useEffect } from "react";

export function ThemeProvider({ children }: { children: React.ReactNode }) {
  useEffect(() => {
    const applyTheme = (theme: string) => {
      const root = document.documentElement;
      if (theme === "dark") {
        root.classList.add("dark");
        root.style.colorScheme = "dark";
      } else {
        root.classList.remove("dark");
        root.style.colorScheme = "light";
      }
    };

    const theme = localStorage.getItem("sla_theme") || "dark";
    applyTheme(theme);

    const handleStorageChange = (e: StorageEvent) => {
      if (e.key === "sla_theme" && e.newValue) {
        applyTheme(e.newValue);
      }
    };

    window.addEventListener("storage", handleStorageChange);

    const observer = new MutationObserver((mutations) => {
      mutations.forEach((mutation) => {
        if (mutation.attributeName === "class") {
          const currentTheme = localStorage.getItem("sla_theme") || "dark";
          const hasDark = document.documentElement.classList.contains("dark");
          const shouldHaveDark = currentTheme === "dark";
          if (hasDark !== shouldHaveDark) {
            applyTheme(currentTheme);
          }
        }
      });
    });

    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["class"],
    });

    const timeoutId = setTimeout(() => observer.disconnect(), 500);

    return () => {
      clearTimeout(timeoutId);
      observer.disconnect();
      window.removeEventListener("storage", handleStorageChange);
    };
  }, []);

  return <>{children}</>;
}
