import { ClerkProvider } from "@clerk/nextjs";
import { GeistPixelLine } from "geist/font/pixel";
import type { Metadata } from "next";
import { Inter, JetBrains_Mono } from "next/font/google";
import type { ReactNode } from "react";

import { Providers } from "@/components/providers";
import { SITE_URL } from "@/lib/brand";

import "./globals.css";

const inter = Inter({ subsets: ["latin"], variable: "--font-inter", display: "swap" });
const jetbrains = JetBrains_Mono({ subsets: ["latin"], variable: "--font-jetbrains", display: "swap" });

const DESCRIPTION =
  "KIO reviews every pull request with the code around it, verifies fixes in a sandbox, and never changes your repository without your approval.";

// Canonical URLs are set per page, not here: a root-level canonical would be inherited by every
// page and tell search engines that /explore is a duplicate of the homepage.
export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: { default: "KIO - Context-aware code review", template: "%s · KIO" },
  description: DESCRIPTION,
  openGraph: {
    type: "website",
    siteName: "KIO",
    title: "KIO - Context-aware code review",
    description: DESCRIPTION,
  },
  twitter: {
    card: "summary_large_image",
    title: "KIO - Context-aware code review",
    description: DESCRIPTION,
  },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <ClerkProvider
      signInUrl="/sign-in"
      signUpUrl="/sign-up"
      signInFallbackRedirectUrl="/dashboard"
      signUpFallbackRedirectUrl="/dashboard"
      appearance={{
        variables: {
          colorPrimary: "#1fc7a0",
          colorBackground: "#131727",
          colorText: "#f1f2f6",
          colorTextSecondary: "#8b90a3",
          colorInputBackground: "#0b0e19",
          colorInputText: "#f1f2f6",
          colorNeutral: "#f1f2f6",
          borderRadius: "8px",
        },
      }}
    >
      {/* suppressHydrationWarning: browser extensions inject attributes on <html> before React loads */}
      <html lang="en" suppressHydrationWarning className={`dark ${inter.variable} ${jetbrains.variable} ${GeistPixelLine.variable}`}>
        <body className="min-h-screen font-sans antialiased">
          <Providers>{children}</Providers>
        </body>
      </html>
    </ClerkProvider>
  );
}
