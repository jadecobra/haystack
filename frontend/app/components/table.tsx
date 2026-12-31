import * as React from "react";
import { cn } from "../utils/cn";

export type TableProps = React.ComponentProps<"table"> & {
  framed?: boolean;
  wrapperClassName?: string;
};

export type TableHeadProps = React.ComponentProps<"thead">;
export type TableBodyProps = React.ComponentProps<"tbody">;

export type TableRowVariant = "default" | "even" | "odd" | "group";

export type TableRowProps = React.ComponentProps<"tr"> & {
  variant?: TableRowVariant;
};

export type TableHeaderCellVariant = "column" | "group";

export type TableHeaderCellProps = React.ComponentProps<"th"> & {
  variant?: TableHeaderCellVariant;
  bordered?: boolean;
  numeric?: boolean;
};

export type TableCellProps = React.ComponentProps<"td"> & {
  bordered?: boolean;
  striped?: boolean;
  numeric?: boolean;
};

const rowVariantClasses: Record<TableRowVariant, string> = {
  default: "",
  even: "bg-canvas",
  odd: "bg-surface",
  group: "bg-surface",
};

const Table = ({
  className,
  framed = false,
  wrapperClassName,
  ...props
}: TableProps) => {
  return (
    <div
      className={cn(
        "relative w-full overflow-x-auto",
        framed && "rounded-card border border-table-border bg-surface p-4 sm:p-6",
        wrapperClassName,
      )}
    >
      <table
        className={cn(
          "w-full border-separate border-spacing-0 text-left text-role-caption sm:text-role-body",
          className,
        )}
        {...props}
      />
    </div>
  );
};

const TableHead = ({ className, ...props }: TableHeadProps) => {
  return <thead className={cn(className)} {...props} />;
};

const TableBody = ({ className, ...props }: TableBodyProps) => {
  return <tbody className={cn(className)} {...props} />;
};

const TableRow = ({
  className,
  variant = "default",
  ...props
}: TableRowProps) => {
  return (
    <tr className={cn(rowVariantClasses[variant], className)} {...props} />
  );
};

const TableHeaderCell = ({
  className,
  variant = "column",
  bordered = false,
  numeric = false,
  scope,
  ...props
}: TableHeaderCellProps) => {
  const resolvedScope = scope ?? (variant === "group" ? "colgroup" : "col");
  return (
    <th
      scope={resolvedScope}
      className={cn(
        variant === "group"
          ? "border-t-2 border-table-border-group bg-surface py-3 px-2 text-left font-semibold text-strong"
          : cn(
              "border-b border-table-border py-2 px-2 text-left font-semibold text-muted whitespace-nowrap",
              bordered && "border-l border-table-border-subtle",
              numeric && "font-mono tabular-nums",
            ),
        className,
      )}
      {...props}
    />
  );
};

const TableCell = ({
  className,
  bordered = false,
  striped = false,
  numeric = false,
  ...props
}: TableCellProps) => {
  return (
    <td
      className={cn(
        "py-2 px-2 text-body tabular-nums",
        bordered && "border-l border-table-border-subtle",
        striped && "bg-surface-stripe",
        numeric && "font-mono text-role-numeric text-strong",
        className,
      )}
      {...props}
    />
  );
};

export {
  Table,
  TableHead,
  TableBody,
  TableRow,
  TableHeaderCell,
  TableCell,
};
