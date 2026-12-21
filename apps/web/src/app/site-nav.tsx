"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { MODULES, STATUS_LABEL, type ModuleStatus } from "./status";

// Cores do selo de cada estado. "planned" fica neutro de proposito: so o que
// esta no ar ganha cor de "vivo".
const DOT: Record<ModuleStatus, string> = {
  live: "bg-emerald-500",
  done: "bg-sky-500",
  building: "bg-amber-500",
  blocked: "bg-red-500",
  planned: "bg-black/25 dark:bg-white/30",
};

/** Navegacao persistente com o estado de cada modulo (US-043). */
export function SiteNav() {
  const pathname = usePathname();

  return (
    <nav
      aria-label="Modules"
      className="border-b border-black/10 print:hidden dark:border-white/15"
    >
      {/* `relative` prende os `sr-only` (position: absolute) dentro do ul que
          rola; sem ele, eles alargavam a pagina inteira no celular. */}
      <ul className="relative mx-auto flex w-full max-w-5xl gap-1 overflow-x-auto px-4 py-2 text-sm sm:px-6">
        {MODULES.map((item) => {
          const active = pathname === item.href;
          return (
            <li key={item.slug} className="shrink-0">
              <Link
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={`inline-flex items-center gap-2 rounded-md px-3 py-1.5 transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black dark:focus-visible:outline-white ${
                  active
                    ? "bg-black/5 font-medium text-black dark:bg-white/10 dark:text-white"
                    : "text-black/60 hover:bg-black/5 hover:text-black dark:text-white/60 dark:hover:bg-white/10 dark:hover:text-white"
                }`}
              >
                <span
                  aria-hidden="true"
                  className={`h-1.5 w-1.5 rounded-full ${DOT[item.status]}`}
                />
                {item.label}
                <span className="sr-only">({STATUS_LABEL[item.status]})</span>
              </Link>
            </li>
          );
        })}
        {/* Fora de MODULES de proposito: e a jornada do projeto, nao um modulo,
            e nao entra na contagem "N of M modules live". */}
        <li className="shrink-0 border-l border-black/10 pl-1 dark:border-white/15">
          <Link
            href="/evolution"
            aria-current={pathname === "/evolution" ? "page" : undefined}
            className={`inline-flex items-center rounded-md px-3 py-1.5 transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-black dark:focus-visible:outline-white ${
              pathname === "/evolution"
                ? "bg-black/5 font-medium text-black dark:bg-white/10 dark:text-white"
                : "text-black/60 hover:bg-black/5 hover:text-black dark:text-white/60 dark:hover:bg-white/10 dark:hover:text-white"
            }`}
          >
            Evolution
          </Link>
        </li>
      </ul>
    </nav>
  );
}
