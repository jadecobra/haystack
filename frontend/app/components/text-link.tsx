import * as React from "react";
import Link from "next/link";
import { cn } from "../utils/cn";

export type TextLinkProps = React.ComponentProps<typeof Link>;

const textLinkClass =
  "inline-flex min-h-6 min-w-6 items-center rounded-control-md underline underline-offset-4 text-muted hover:text-strong active:text-body transition-colors lm-focus-ring";

const TextLink = ({ className, ...props }: TextLinkProps) => {
  return <Link className={cn(textLinkClass, className)} {...props} />;
};

export { TextLink };
