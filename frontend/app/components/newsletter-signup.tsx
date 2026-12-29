'use client';

import { useId, useRef, useState, type FormEvent } from "react";
import {
  INVALID_EMAIL_MESSAGE,
  SUBSCRIBE_SUCCESS_MESSAGE,
  UPSTREAM_ERROR_MESSAGE,
  isValidEmail,
} from "@/lib/subscribe";
import { cn } from "../utils/cn";

export type NewsletterSignupSource = "footer" | "ticker";

export interface NewsletterSignupProps {
  source: NewsletterSignupSource;
  className?: string;
}

type SubmitStatus = "idle" | "submitting" | "success" | "error";

export function NewsletterSignup({ source, className }: NewsletterSignupProps) {
  const headingId = useId();
  const emailId = useId();
  const errorId = useId();
  const honeypotId = useId();
  const emailInputRef = useRef<HTMLInputElement>(null);

  const [email, setEmail] = useState("");
  const [company, setCompany] = useState("");
  const [status, setStatus] = useState<SubmitStatus>("idle");
  const [errorText, setErrorText] = useState("");

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (status === "submitting") {
      return;
    }

    const trimmedEmail = email.trim();
    if (!isValidEmail(trimmedEmail)) {
      setStatus("error");
      setErrorText(INVALID_EMAIL_MESSAGE);
      emailInputRef.current?.focus();
      return;
    }

    setStatus("submitting");
    setErrorText("");

    try {
      const response = await fetch("/api/subscribe", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: trimmedEmail, company }),
      });

      let payload: Record<string, unknown> = {};
      try {
        const parsed: unknown = await response.json();
        if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
          payload = parsed as Record<string, unknown>;
        }
      } catch {
        payload = {};
      }

      if (response.ok) {
        setStatus("success");
        setEmail("");
        setCompany("");
        return;
      }

      const message =
        typeof payload.error === "string" && payload.error.trim().length > 0
          ? payload.error
          : UPSTREAM_ERROR_MESSAGE;
      setStatus("error");
      setErrorText(message);
    } catch {
      setStatus("error");
      setErrorText(UPSTREAM_ERROR_MESSAGE);
    }
  };

  return (
    <section
      data-testid={`newsletter-signup-${source}`}
      data-source={source}
      className={cn("w-full text-left", className)}
    >
      <h2
        id={headingId}
        className="text-base sm:text-lg font-semibold text-foreground"
      >
        LongMuch newsletter
      </h2>
      <p className="mt-1 text-sm text-muted">
        Get occasional notes on annual 10-K metrics and owner earnings.
      </p>

      {status === "success" ? (
        <p
          role="status"
          aria-live="polite"
          data-testid={`newsletter-success-${source}`}
          className="mt-4 text-sm sm:text-base text-zinc-200"
        >
          {SUBSCRIBE_SUCCESS_MESSAGE}
        </p>
      ) : (
        <form
          action="/api/subscribe"
          method="POST"
          onSubmit={handleSubmit}
          noValidate
          aria-labelledby={headingId}
          className="relative mt-4"
        >
          <div aria-hidden="true" className="sr-only">
            <label htmlFor={honeypotId}>Company</label>
            <input
              id={honeypotId}
              name="company"
              type="text"
              tabIndex={-1}
              autoComplete="off"
              value={company}
              onChange={(event) => setCompany(event.target.value)}
            />
          </div>

          <div className="flex flex-col sm:flex-row sm:items-end gap-3">
            <div className="flex flex-col gap-1.5 min-w-0 sm:flex-1">
              <label
                htmlFor={emailId}
                className="text-sm font-medium text-zinc-300"
              >
                Email address
              </label>
              <input
                ref={emailInputRef}
                id={emailId}
                name="email"
                type="email"
                autoComplete="email"
                autoCapitalize="none"
                autoCorrect="off"
                spellCheck={false}
                inputMode="email"
                enterKeyHint="send"
                required
                aria-invalid={status === "error" ? "true" : "false"}
                aria-describedby={status === "error" ? errorId : undefined}
                placeholder="you@example.com"
                value={email}
                onChange={(event) => {
                  setEmail(event.target.value);
                  if (status === "error") {
                    setStatus("idle");
                    setErrorText("");
                  }
                }}
                className={cn(
                  "w-full min-w-0 min-h-12 rounded-lg border bg-surface px-3.5 py-2.5 text-base text-foreground placeholder:text-muted-2 focus:outline-none focus:border-edge-focus focus-visible:ring-2 focus-visible:ring-edge-focus/40 focus-visible:ring-offset-2 focus-visible:ring-offset-canvas",
                  status === "error" ? "border-danger" : "border-edge-strong",
                )}
              />
            </div>

            <button
              type="submit"
              disabled={status === "submitting"}
              className="min-h-12 w-full sm:w-auto shrink-0 rounded-lg bg-accent hover:bg-zinc-100 px-5 py-2.5 text-base font-semibold text-accent-fg transition-colors disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-edge-focus/40 focus-visible:ring-offset-2 focus-visible:ring-offset-canvas"
            >
              {status === "submitting" ? "Subscribing…" : "Subscribe"}
            </button>
          </div>

          {status === "error" ? (
            <p
              id={errorId}
              role="alert"
              data-testid={`newsletter-error-${source}`}
              className="mt-2 text-sm text-danger"
            >
              {errorText}
            </p>
          ) : null}
        </form>
      )}
    </section>
  );
}
