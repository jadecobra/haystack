'use client';

import { useState } from "react";
import {
  Button,
  Card,
  DisclosureButton,
  Input,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeaderCell,
  TableRow,
  TextLink,
} from "../components";

export function PrimitivesWorkbench() {
  const [collapsedDemoOpen, setCollapsedDemoOpen] = useState(false);
  const [expandedDemoOpen, setExpandedDemoOpen] = useState(true);
  const [tickerValue, setTickerValue] = useState("");
  const [hasError, setHasError] = useState(true);

  return (
    <div className="space-y-6">
      <Card variant="raised" className="space-y-6">
        <div className="space-y-1">
          <h3 className="text-role-card text-strong">Button</h3>
          <p className="text-role-caption text-muted">
            Four semantic variants and three sizes on the 4px spacing scale. Default{" "}
            <code className="font-mono text-body">md</code> and{" "}
            <code className="font-mono text-body">lg</code> meet the 44px minimum target height.
          </p>
        </div>

        <div className="space-y-4">
          <div className="space-y-2">
            <p className="text-role-caption text-subtle">Variants (default md, 44px+)</p>
            <div className="flex flex-wrap items-center gap-3">
              <Button variant="primary" data-testid="design-btn-primary">
                Primary
              </Button>
              <Button variant="secondary" data-testid="design-btn-secondary">
                Secondary
              </Button>
              <Button variant="ghost" data-testid="design-btn-ghost">
                Ghost
              </Button>
              <Button variant="danger" data-testid="design-btn-danger">
                Danger
              </Button>
            </div>
          </div>

          <div className="space-y-2">
            <p className="text-role-caption text-subtle">Sizes (sm 24px+, md 44px+, lg 48px+)</p>
            <div className="flex flex-wrap items-center gap-3">
              <Button size="sm" variant="secondary" data-testid="design-btn-size-sm">
                Small (sm)
              </Button>
              <Button size="md" variant="primary" data-testid="design-btn-size-md">
                Medium (md)
              </Button>
              <Button size="lg" variant="primary" data-testid="design-btn-size-lg">
                Large (lg)
              </Button>
            </div>
          </div>

          <div className="space-y-2">
            <p className="text-role-caption text-subtle">Disabled states</p>
            <div className="flex flex-wrap items-center gap-3">
              <Button variant="primary" disabled>
                Primary disabled
              </Button>
              <Button variant="secondary" disabled>
                Secondary disabled
              </Button>
              <Button variant="ghost" disabled>
                Ghost disabled
              </Button>
              <Button variant="danger" disabled>
                Danger disabled
              </Button>
            </div>
          </div>

          <div className="space-y-2">
            <p className="text-role-caption text-subtle">Focus state preview (lm-focus-ring)</p>
            <div className="flex flex-wrap items-center gap-3">
              <Button
                variant="primary"
                className="outline-2 outline-offset-2 outline-edge-focus"
              >
                Focused primary
              </Button>
              <Button
                variant="secondary"
                className="outline-2 outline-offset-2 outline-edge-focus"
              >
                Focused secondary
              </Button>
            </div>
          </div>
        </div>
      </Card>

      <Card variant="raised" className="space-y-6">
        <div className="space-y-1">
          <h3 className="text-role-card text-strong">Input</h3>
          <p className="text-role-caption text-muted">
            44px minimum height, <code className="font-mono text-body">--lm-edge-control</code>{" "}
            border, high-contrast placeholder, <code className="font-mono text-body">aria-invalid</code>{" "}
            error styling, and <code className="font-mono text-body">.lm-focus-ring</code>.
          </p>
        </div>

        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <div className="space-y-2">
            <label htmlFor="design-input-default" className="block text-role-caption text-body">
              Default
            </label>
            <Input
              id="design-input-default"
              data-testid="design-input-default"
              placeholder="enter stock ticker e.g. AAPL"
              value={tickerValue}
              onChange={(event) => setTickerValue(event.target.value)}
            />
          </div>

          <div className="space-y-2">
            <label htmlFor="design-input-focus" className="block text-role-caption text-body">
              Focus ring preview
            </label>
            <Input
              id="design-input-focus"
              defaultValue="MSFT"
              className="outline-2 outline-offset-2 outline-edge-focus"
            />
          </div>

          <div className="space-y-2">
            <label htmlFor="design-input-error" className="block text-role-caption text-body">
              Error (aria-invalid)
            </label>
            <Input
              id="design-input-error"
              data-testid="design-input-error"
              defaultValue="INVALID!"
              aria-invalid={hasError}
              aria-describedby={hasError ? "design-input-error-msg" : undefined}
              onChange={(event) => setHasError(event.target.value.trim() !== "AAPL")}
            />
            {hasError && (
              <p id="design-input-error-msg" role="alert" className="text-role-caption text-danger">
                Enter a valid ticker symbol (try AAPL to clear).
              </p>
            )}
          </div>

          <div className="space-y-2">
            <label htmlFor="design-input-disabled" className="block text-role-caption text-body">
              Disabled
            </label>
            <Input
              id="design-input-disabled"
              data-testid="design-input-disabled"
              defaultValue="BRK.B"
              disabled
            />
          </div>
        </div>
      </Card>

      <div className="space-y-3">
        <h3 className="text-role-card text-strong">Card</h3>
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <Card variant="raised" className="space-y-2">
            <p className="font-mono text-role-caption text-strong">variant=&quot;raised&quot;</p>
            <p className="text-role-body text-body">
              Uses <code className="font-mono text-strong">bg-surface</code> and{" "}
              <code className="font-mono text-strong">border-edge-strong</code> for primary data
              panels and metrics cards.
            </p>
          </Card>

          <Card variant="muted" className="space-y-2">
            <p className="font-mono text-role-caption text-strong">variant=&quot;muted&quot;</p>
            <p className="text-role-body text-body">
              Uses <code className="font-mono text-strong">bg-surface-muted</code> and{" "}
              <code className="font-mono text-strong">border-edge</code> for quiet documentation
              and caveat blocks.
            </p>
          </Card>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <Card variant="raised" className="space-y-4">
          <div className="space-y-1">
            <h3 className="text-role-card text-strong">TextLink</h3>
            <p className="text-role-caption text-muted">
              Minimum 24px inline target, hover and active ink shift, and keyboard focus ring.
            </p>
          </div>
          <div className="space-y-3">
            <p className="text-role-body text-body">
              Inline link inside copy:{" "}
              <TextLink href="/docs" data-testid="design-textlink-inline">
                How metrics are calculated
              </TextLink>
              .
            </p>
            <div className="flex flex-wrap items-center gap-4">
              <TextLink href="/" data-testid="design-textlink-default">
                Default / hover / active
              </TextLink>
              <TextLink
                href="/screen"
                className="outline-2 outline-offset-2 outline-edge-focus"
              >
                Focus preview
              </TextLink>
            </div>
          </div>
        </Card>

        <Card variant="raised" className="space-y-4">
          <div className="space-y-1">
            <h3 className="text-role-card text-strong">DisclosureButton</h3>
            <p className="text-role-caption text-muted">
              24px+ toggle button with animated caret, hover/active ink states, and focus ring.
            </p>
          </div>
          <div className="space-y-3">
            <div className="space-y-2">
              <DisclosureButton
                sectionId="design-collapsed"
                open={collapsedDemoOpen}
                onToggle={() => setCollapsedDemoOpen((prev) => !prev)}
              >
                Collapsed by default (click to toggle)
              </DisclosureButton>
              {collapsedDemoOpen && (
                <p className="pl-4 text-role-caption text-muted">
                  Expanded panel content rendered when open is true.
                </p>
              )}
            </div>

            <div className="space-y-2">
              <DisclosureButton
                sectionId="design-expanded"
                open={expandedDemoOpen}
                onToggle={() => setExpandedDemoOpen((prev) => !prev)}
              >
                Expanded by default (click to toggle)
              </DisclosureButton>
              {expandedDemoOpen && (
                <p className="pl-4 text-role-caption text-muted">
                  Caret rotates 90 degrees when open; motion respects reduced-motion preferences.
                </p>
              )}
            </div>
          </div>
        </Card>
      </div>

      <Card variant="raised" className="space-y-4">
        <div className="space-y-1">
          <h3 className="text-role-card text-strong">Table</h3>
          <p className="text-role-caption text-muted">
            Responsive horizontal scroll wrapper, semantic borders, 4px-scale cell padding,{" "}
            <code className="font-mono text-body">scope</code> and{" "}
            <code className="font-mono text-body">aria-sort</code> pass-through, and{" "}
            <code className="font-mono text-body">tabular-nums</code> numeric alignment.
          </p>
        </div>
        <Table framed data-testid="design-table-sample">
          <TableHead>
            <TableRow>
              <TableHeaderCell scope="col">Ticker</TableHeaderCell>
              <TableHeaderCell scope="col" bordered>
                Company
              </TableHeaderCell>
              <TableHeaderCell scope="col" aria-sort="descending" bordered>
                OE yield
              </TableHeaderCell>
              <TableHeaderCell scope="col" bordered>
                Prior close
              </TableHeaderCell>
            </TableRow>
          </TableHead>
          <TableBody>
            <TableRow variant="even">
              <TableCell>
                <TextLink href="/AAPL" className="text-strong">
                  AAPL
                </TextLink>
              </TableCell>
              <TableCell bordered>Apple Inc.</TableCell>
              <TableCell bordered striped numeric>
                3.21%
              </TableCell>
              <TableCell bordered numeric>
                $228.50
              </TableCell>
            </TableRow>
            <TableRow variant="odd">
              <TableCell>
                <TextLink href="/MSFT" className="text-strong">
                  MSFT
                </TextLink>
              </TableCell>
              <TableCell bordered>Microsoft Corporation</TableCell>
              <TableCell bordered striped numeric>
                2.45%
              </TableCell>
              <TableCell bordered numeric>
                $415.20
              </TableCell>
            </TableRow>
          </TableBody>
        </Table>
      </Card>
    </div>
  );
}
