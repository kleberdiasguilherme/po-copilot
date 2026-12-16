import type { Metadata } from "next";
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
      </body>
    </html>
  );
}
