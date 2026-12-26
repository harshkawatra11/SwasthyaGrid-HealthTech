import type { Metadata } from "next";
import { GeistMono } from "geist/font/mono";
import { GeistSans } from "geist/font/sans";
import { THEME_INIT_SCRIPT } from "@/lib/theme";
import "./globals.css";

export const metadata: Metadata = {
  title: "SwasthyaGrid AI: District Health Operations Center",
  description:
    "An AI district health operations center that predicts, explains, and recommends resource redistribution across PHCs and CHCs. Human always in the loop.",
  keywords: ["healthcare", "AI", "district health", "PHC", "Sarvam AI", "stockout", "medicine supply"],
  openGraph: {
    title: "SwasthyaGrid AI",
    description: "Predictive · Prescriptive · Explainable · Human-Governed",
    url: process.env.NEXT_PUBLIC_SITE_URL ?? "https://swasthyagrid.vercel.app",
    siteName: "SwasthyaGrid AI",
    locale: "en_IN",
    type: "website",
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="en"
      data-theme="light"
      suppressHydrationWarning
      className={`${GeistSans.variable} ${GeistMono.variable} h-full antialiased`}
    >
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      </head>
      <body className="min-h-full flex flex-col bg-bg text-text">{children}</body>
    </html>
  );
}
