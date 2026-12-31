import { Card, PageShell, TextLink } from "../components";
import { LOCKED_LABELS } from "@/lib/locked-labels";
import { resolveDocsModel } from "@/lib/metrics-catalog";

export const metadata = {
  title: "How metrics are calculated - LongMuch",
  description: "How LongMuch metrics are calculated and what they mean.",
};

export default function DocsPage() {
  const model = resolveDocsModel(LOCKED_LABELS);

  return (
    <PageShell maxWidth="prose" textAlign="start">
      <p className="mb-6 text-role-caption text-subtle">
        <TextLink href="/">Back to LongMuch</TextLink>
      </p>

      <h1 className="text-role-display text-strong mb-4">
        {model.title}
      </h1>
      <p className="text-role-body text-muted mb-8 md:mb-12">
        What each row on the Analyze table means.
      </p>

      <section className="space-y-4 mb-12 sm:mb-16">
        <h2 className="text-role-section text-strong">
          Primer
        </h2>
        {model.primer.map((block) => (
          <Card key={block.id} variant="muted">
            <h3
              id={block.id}
              className="text-role-card text-strong mb-2 scroll-mt-8"
            >
              {block.heading}
            </h3>
            <ul className="list-disc pl-6 space-y-2 text-role-body text-body">
              {block.items.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </Card>
        ))}
      </section>

      <section className="space-y-4">
        <h2 className="text-role-section text-strong">
          Metrics
        </h2>
        {model.entries.map((entry) => (
          <Card key={entry.label} variant="muted">
            <h3
              id={entry.anchor}
              className="text-role-card text-strong mb-3 scroll-mt-8"
            >
              {entry.label}
            </h3>
            <dl className="space-y-2 text-role-body">
              <div>
                <dt className="text-role-caption text-muted">Formula</dt>
                <dd className="text-role-formula font-mono text-formula mt-1">
                  {entry.formula}
                </dd>
              </div>
              <div>
                <dt className="text-role-caption text-muted">Meaning</dt>
                <dd className="text-role-body text-body mt-1">{entry.meaning}</dd>
              </div>
            </dl>
          </Card>
        ))}
      </section>

      <p className="mt-12 text-role-caption text-subtle">
        <TextLink href="/">Back to LongMuch</TextLink>
      </p>
    </PageShell>
  );
}
