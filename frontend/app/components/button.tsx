import * as React from "react";
import { cn } from "../utils/cn";

export type ButtonVariant = "primary" | "secondary" | "ghost" | "danger";
export type ButtonSize = "sm" | "md" | "lg";

export type ButtonProps = React.ComponentProps<"button"> & {
  variant?: ButtonVariant;
  size?: ButtonSize;
};

const baseClass =
  "inline-flex items-center justify-center gap-2 shrink-0 rounded-control-md font-semibold transition-colors lm-focus-ring disabled:pointer-events-none disabled:opacity-50";

const variantClasses: Record<ButtonVariant, string> = {
  primary: "bg-accent text-accent-fg hover:bg-accent-hover active:opacity-90",
  secondary:
    "border border-edge-control bg-surface text-strong hover:bg-surface-hover active:bg-surface-active",
  ghost:
    "bg-transparent text-body hover:bg-surface-hover hover:text-strong active:bg-surface-active",
  danger:
    "border border-danger bg-canvas text-danger hover:bg-surface active:bg-surface-hover",
};

const sizeClasses: Record<ButtonSize, string> = {
  sm: "min-h-6 min-w-6 px-3 py-1 text-role-caption",
  md: "min-h-11 min-w-11 px-4 py-2 text-role-body",
  lg: "min-h-12 min-w-11 px-6 py-3 text-role-card",
};

const Button = ({
  className,
  type = "button",
  variant = "primary",
  size = "md",
  ...props
}: ButtonProps) => {
  return (
    <button
      type={type}
      className={cn(
        baseClass,
        variantClasses[variant],
        sizeClasses[size],
        className,
      )}
      {...props}
    />
  );
};

export { Button };
