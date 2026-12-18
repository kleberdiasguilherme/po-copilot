import type { Metadata } from "next";
import Link from "next/link";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";
import { SiteNav } from "./site-nav";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  // Explicito para o og:image sempre sair no dominio estavel: sem isto, a
  // Vercel pode preencher a URL do deployment (com hash), e o LinkedIn guarda
  // em cache o preview do primeiro compartilhamento.
  metadataBase: new URL("https://po-copilot-kleberdias.vercel.app"),
  title: "PO Copilot — user stories with testable acceptance criteria",
  description:
    "Describe a product problem and get a user story with Gherkin acceptance criteria, a definition of done and edge cases in seconds.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}
    >
      <body className="min-h-full flex flex-col">
        <SiteNav />
        {children}
        <footer className="border-t border-black/10 print:hidden dark:border-white/15">
          <div className="mx-auto flex w-full max-w-5xl gap-4 px-6 py-4 text-xs text-black/60 sm:px-8 dark:text-white/60">
            <Link href="/privacy" className="underline underline-offset-2 hover:text-black dark:hover:text-white">
              Privacy &amp; your data
            </Link>
            <span>Free demo — use synthetic data only.</span>
          </div>
        </footer>
      </body>
    </html>
  );
}
