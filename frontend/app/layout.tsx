import type { Metadata } from "next";
import { JetBrains_Mono, Manrope } from "next/font/google";
import { ThemeSync, THEME_SCRIPT } from "@/components/Theme";
import { Toaster } from "@/components/Toaster";
import "./globals.css";

const body = Manrope({ variable: "--font-body", subsets: ["latin"] });
const mono = JetBrains_Mono({
  variable: "--font-mono-face",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: {
    default: "TestPilot | find what is broken before your users do",
    template: "%s · TestPilot",
  },
  description:
    "TestPilot opens your site in a real browser, works out what to test, runs every check and reports bugs with a screenshot, logs and steps to reproduce.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`${body.variable} ${mono.variable} h-full`}
      suppressHydrationWarning
    >
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
      </head>
      <body className="min-h-full">
        {children}
        <Toaster />
        <ThemeSync />
      </body>
    </html>
  );
}
