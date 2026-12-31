import * as React from "react";
import { docsNavLink, oeComparisonLinks } from "@/lib/sectorTable";
import { cn } from "../utils/cn";
import { NewsletterSignup } from "./newsletter-signup";
import { TextLink } from "./text-link";

export interface PageShellProps {
  children: React.ReactNode;
  maxWidth?: "wide" | "prose";
  centerViewport?: boolean;
  textAlign?: "center" | "start";
  className?: string;
}

const maxWidthClass = {
  wide: "max-w-page",
  prose: "max-w-reading",
} as const;

const textAlignClass = {
  center: "text-center",
  start: "text-left",
} as const;

const PageShell = ({
  children,
  maxWidth = "wide",
  centerViewport = false,
  textAlign = "start",
  className,
}: PageShellProps) => {
  const navListClass = cn(
    "flex flex-wrap gap-x-4 gap-y-2",
    textAlign === "center" && "justify-center",
  );

  return (
    <div className="min-h-dvh bg-canvas text-body overflow-x-hidden flex flex-col">
      <main
        className={cn(
          "flex-1",
          centerViewport && "flex items-center justify-center",
        )}
      >
        <div
          className={cn(
            "w-full mx-auto px-gutter-sm sm:px-gutter-md",
            maxWidthClass[maxWidth],
            centerViewport ? "py-8 sm:py-16" : "py-12 sm:py-16",
            textAlignClass[textAlign],
            className,
          )}
        >
          {children}
        </div>
      </main>
      <footer
        data-testid="site-footer"
        className="border-t border-edge bg-canvas text-body"
      >
        <div
          className={cn(
            "w-full mx-auto px-gutter-sm sm:px-gutter-md py-8 sm:py-12 space-y-8",
            maxWidthClass[maxWidth],
            textAlignClass[textAlign],
          )}
        >
          <NewsletterSignup source="footer" className="mx-auto max-w-xl" />
          <div className="space-y-2 text-subtle text-role-caption px-1">
            <nav
              aria-label="Site navigation"
              data-testid="site-nav"
              className="space-y-2"
            >
              <ul className={navListClass}>
                <li>
                  <TextLink href={docsNavLink().href}>
                    {docsNavLink().label}
                  </TextLink>
                </li>
              </ul>
              <p>OE Comparison:</p>
              <ul className={navListClass}>
                {oeComparisonLinks().map((link) => (
                  <li key={link.href}>
                    <TextLink href={link.href}>{link.label}</TextLink>
                  </li>
                ))}
              </ul>
            </nav>
            <p className="pt-1">© 2026 JadeCobra LLC</p>
            <p data-testid="maker-line">
              from the same maker{" "}
              <TextLink
                href="https://www.pumpingpython.com/?ref=longmuch"
                data-testid="maker-link"
              >
                how do i know my code works?
              </TextLink>
            </p>
          </div>
        </div>
      </footer>
    </div>
  );
};

export { PageShell };
