"use client";

import * as React from "react";
import { cellDelayMs } from "../../lib/tableAnimation";
import { cn } from "../utils/cn";

export type DataTableGroupRow = {
  kind: "group";
  title: string;
};

export type DataTableDataRow = {
  kind: "data";
  cells: React.ReactNode[];
};

export type DataTableRow = DataTableGroupRow | DataTableDataRow | React.ReactNode[];

export interface DataTableProps {
  className?: string;
  framed?: boolean;
  headers: React.ReactNode[];
  loading?: boolean;
  rows: DataTableRow[];
}

const DataTable = ({
  className,
  framed = false,
  headers,
  loading = false,
  rows,
}: DataTableProps) => {
  const [prevLoading, setPrevLoading] = React.useState(loading);
  const [revealOnReady, setRevealOnReady] = React.useState(false);

  if (loading !== prevLoading) {
    setPrevLoading(loading);
    if (prevLoading && !loading) {
      setRevealOnReady(true);
    } else if (loading) {
      setRevealOnReady(false);
    }
  }

  // Match wrapper when framed; otherwise even-row stripe (first body row).
  const headerBg = framed ? "bg-surface" : "bg-canvas";

  return (
    <div
      className={cn(
        "max-h-[70vh] overflow-auto",
        framed && "rounded-card border border-edge bg-surface p-3 sm:p-6",
        className
      )}
    >
      <table
        aria-busy={loading || undefined}
        className="w-full min-w-[36rem] text-sm sm:text-base border-separate border-spacing-0"
      >
        <thead>
          <tr className="border-b border-edge">
            {headers.map((header, index) => (
              <th
                key={index}
                className={cn(
                  "text-left py-2 sm:py-3 px-2 font-semibold text-zinc-400 whitespace-nowrap sticky top-0 border-b border-edge",
                  headerBg,
                  index === 0 ? "left-0 z-30" : "z-20 border-l border-edge/40"
                )}
              >
                {header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, rowIndex) => {
            if (!Array.isArray(row) && row.kind === "group") {
              const isFirstGroup = !rows
                .slice(0, rowIndex)
                .some((r) => !Array.isArray(r) && r.kind === "group");
              return (
                <tr key={`group-${rowIndex}`} className="bg-surface">
                  <th
                    colSpan={Math.max(headers.length, 1)}
                    scope="colgroup"
                    className={cn(
                      "text-left py-3 sm:py-4 px-2 font-semibold text-zinc-100 bg-surface border-t-2 border-zinc-600",
                      !isFirstGroup && "pt-5 sm:pt-6"
                    )}
                  >
                    {row.title}
                  </th>
                </tr>
              );
            }
            const cells = Array.isArray(row) ? row : row.cells;
            const dataIndex = rows
              .slice(0, rowIndex)
              .filter((r) => Array.isArray(r) || (!Array.isArray(r) && r.kind === "data"))
              .length;
            const stripe = dataIndex % 2 === 0 ? "bg-canvas" : "bg-surface";
            return (
              <tr key={rowIndex} className={stripe}>
                {cells.map((cell, cellIndex) => {
                  const delay =
                    cellIndex > 0 ? cellDelayMs(dataIndex, cellIndex - 1) : 0;
                  const showSkeleton =
                    loading && cell === "—" && cellIndex > 0;
                  const showReveal =
                    revealOnReady && !loading && cellIndex > 0;
                  const delayStyle = {
                    "--lm-cell-delay": `${delay}ms`,
                  } as React.CSSProperties;

                  return (
                    <td
                      key={cellIndex}
                      className={cn(
                        "py-2 sm:py-3 px-2 text-zinc-300",
                        cellIndex === 0
                          ? `whitespace-normal max-w-[16rem] sm:max-w-xs sticky left-0 z-10 ${stripe}`
                          : cn(
                              "whitespace-nowrap border-l border-edge/40",
                              cellIndex % 2 === 1 && "bg-zinc-400/[0.04]"
                            ),
                        loading && cell === "—" && cellIndex === 0 && "text-zinc-500"
                      )}
                    >
                      {showSkeleton ? (
                        <>
                          <span
                            aria-hidden="true"
                            className="lm-skeleton-bar"
                            style={delayStyle}
                          />
                          <span className="sr-only">—</span>
                        </>
                      ) : showReveal ? (
                        <span
                          className="lm-cell-reveal inline-block"
                          style={delayStyle}
                        >
                          {cell}
                        </span>
                      ) : (
                        cell
                      )}
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
};

export { DataTable };
