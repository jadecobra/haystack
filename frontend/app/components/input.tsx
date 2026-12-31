import * as React from "react";
import { cn } from "../utils/cn";

export type InputProps = React.ComponentProps<"input">;

const inputClass =
  "w-full sm:flex-1 min-w-0 min-h-11 rounded-control-md border border-edge-control bg-surface px-4 py-2 text-role-body text-strong placeholder:text-subtle transition-colors lm-focus-ring aria-invalid:border-danger disabled:cursor-not-allowed disabled:opacity-50";

const Input = ({ className, type = "text", ...props }: InputProps) => {
  return <input type={type} className={cn(inputClass, className)} {...props} />;
};

export { Input };
