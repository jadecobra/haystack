import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import { GoogleAnalytics } from "./components/google-analytics";
import { NewsletterSignup } from "./components/newsletter-signup";
import "./globals.css";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  metadataBase: new URL("https://longmuch.com"),
  title: "LongMuch - How much? How long?",
  description:
    "Fundamental Analysis to answer two questions - How much? How long?",
  icons: {
    icon: [
      { url: "/favicon.svg", type: "image/svg+xml" },
      { url: "/favicon.ico", sizes: "any" },
    ],
    shortcut: "/favicon.ico",
  },
};

export const viewport = {
  width: "device-width",
  initialScale: 1,
  maximumScale: 5,
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" style={{ colorScheme: "dark" }}>
      <body
        className={`${geistSans.variable} ${geistMono.variable} antialiased`}
      >
        {children}
        <footer
          data-testid="site-footer"
          className="border-t border-edge bg-canvas text-foreground"
        >
          <div className="w-full max-w-7xl mx-auto px-4 sm:px-6 py-8 sm:py-10">
            <NewsletterSignup source="footer" className="mx-auto max-w-xl" />
          </div>
        </footer>
        <GoogleAnalytics />
      </body>
    </html>
  );
}
