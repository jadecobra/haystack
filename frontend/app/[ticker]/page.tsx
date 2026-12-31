import type { Metadata } from 'next';
import { notFound, permanentRedirect } from 'next/navigation';
import { Suspense } from 'react';
import { AnalyzePage } from '../analyze-page';
import { NewsletterSignup } from '../components/newsletter-signup';
import { companyNameFromScreen } from '../utils/screen-name';
import { normalizeTickerSegment } from '../utils/ticker';
import snapshot from '../../public/screen/sp1500-oe-yield.json';
import { PLACEHOLDER_YEARS } from '@/lib/analysis';
import { fetchInitialAnalyze } from '@/lib/analyzeServer';
import { parseSectorSnapshot } from '@/lib/sectorTable';
import { tickerSeoSentence, tickerSeoSummary } from '@/lib/tickerSeo';

export const maxDuration = 60;

/** Plain-text summary from the bundled screen file; no backend call (#321). */
function TickerSeoSummary({ symbol }: { symbol: string }) {
  const summary = tickerSeoSummary(snapshot.rows, symbol);
  if (!summary) return null;
  const facts = [summary.sector, summary.indexLabel].filter(Boolean).join(' · ');
  return (
    <section
      className="mx-auto mb-8 w-full max-w-4xl text-left text-sm sm:text-base text-zinc-300"
      data-testid="ticker-seo-summary"
    >
      <h2 className="text-lg sm:text-xl font-semibold text-zinc-100">
        {summary.name} ({summary.ticker})
      </h2>
      {facts ? <p className="text-zinc-400">{facts}</p> : null}
      <p>{tickerSeoSentence(summary)}</p>
    </section>
  );
}

type PageProps = {
  params: Promise<{ ticker: string }>;
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

function shareTitle(symbol: string, company: string | null): string {
  return company ? `${symbol} · ${company} | LongMuch` : `${symbol} | LongMuch`;
}

function shareDescription(symbol: string, company: string | null): string {
  if (company) {
    return `How much? How long? for ${company} (${symbol}) — multi-year 10-K ratios and per-share fundamentals.`;
  }
  return `How much? How long? for ${symbol} — multi-year 10-K ratios and per-share fundamentals.`;
}

export async function generateMetadata({ params }: PageProps): Promise<Metadata> {
  const { ticker: raw } = await params;
  const symbol = normalizeTickerSegment(raw);
  if (!symbol) {
    return {
      title: 'LongMuch',
      description: 'How much? How long?',
    };
  }

  const company = companyNameFromScreen(symbol);

  const title = shareTitle(symbol, company);
  const description = shareDescription(symbol, company);

  return {
    title,
    description,
    alternates: {
      canonical: `/${symbol}`,
    },
    openGraph: {
      title,
      description,
      url: `/${symbol}`,
      type: 'website',
    },
    twitter: {
      card: 'summary_large_image',
      title,
      description,
    },
  };
}

function decodedSegment(raw: string): string | null {
  try {
    return decodeURIComponent(raw);
  } catch {
    return null;
  }
}

async function TickerAnalysis({
  symbol,
  openParam,
}: {
  symbol: string;
  openParam: string | null;
}) {
  const initialView = await fetchInitialAnalyze(symbol);
  const initialSectorSnap =
    initialView.kind === 'ready' && initialView.data.classification?.scheme === 'gics'
      ? parseSectorSnapshot(snapshot)
      : null;

  return (
    <AnalyzePage
      key={symbol}
      initialTicker={symbol}
      seoSummary={
        initialView.kind === 'ready' ? undefined : (
          <TickerSeoSummary symbol={symbol} />
        )
      }
      afterResults={
        <div className="mx-auto mt-8 w-full max-w-xl text-left">
          <NewsletterSignup source="ticker" />
        </div>
      }
      initialOpenSections={openParam}
      initialView={initialView}
      initialSectorSnap={initialSectorSnap}
    />
  );
}

export default async function TickerPage({ params, searchParams }: PageProps) {
  const { ticker: raw } = await params;
  const { open } = await searchParams;
  const decoded = decodedSegment(raw);
  const symbol = normalizeTickerSegment(raw);
  if (!decoded || !symbol) {
    notFound();
  }
  if (decoded !== symbol) {
    permanentRedirect(`/${symbol}`);
  }

  const openParam = typeof open === 'string' ? open : null;

  return (
    <Suspense
      fallback={
        <AnalyzePage
          key={symbol}
          initialTicker={symbol}
          seoSummary={<TickerSeoSummary symbol={symbol} />}
          afterResults={
            <div className="mx-auto mt-8 w-full max-w-xl text-left">
              <NewsletterSignup source="ticker" />
            </div>
          }
          initialOpenSections={openParam}
          initialView={{
            kind: 'waiting',
            ticker: symbol,
            startedAt: 0,
            skeleton: { years: [...PLACEHOLDER_YEARS] },
          }}
        />
      }
    >
      <TickerAnalysis symbol={symbol} openParam={openParam} />
    </Suspense>
  );
}
