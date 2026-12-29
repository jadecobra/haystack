import { readFile } from "node:fs/promises";
import path from "node:path";
import { connection } from "next/server";
import { backendOrigin } from "@/lib/backendOrigin";
import { parseSectorSnapshot, type SectorSnapshot } from "@/lib/sectorTable";

const UPSTREAM_TIMEOUT_MS = 15_000;
const SCREEN_SLUGS = ["sp500-oe-yield", "sp1500-oe-yield"] as const;

export type ScreenSlug = (typeof SCREEN_SLUGS)[number];

export type LoadedSnapshot = { raw: unknown; snap: SectorSnapshot };

export function isScreenSlug(value: string): value is ScreenSlug {
  return (SCREEN_SLUGS as readonly string[]).includes(value);
}

async function fetchUpstream(
  slug: ScreenSlug,
  timeoutMs: number = UPSTREAM_TIMEOUT_MS,
): Promise<unknown> {
  try {
    const upstream = await fetch(`${backendOrigin()}/screen/${slug}`, {
      cache: "no-store",
      signal: AbortSignal.timeout(timeoutMs),
    });
    return upstream.ok ? ((await upstream.json()) as unknown) : null;
  } catch {
    return null;
  }
}

async function readSeed(slug: ScreenSlug): Promise<unknown> {
  const filePath = path.join(process.cwd(), "public", "screen", `${slug}.json`);
  try {
    return JSON.parse(await readFile(filePath, "utf8")) as unknown;
  } catch {
    return null;
  }
}

function withStale(payload: unknown, note: string): unknown {
  if (typeof payload !== "object" || payload === null) return payload;
  const body = payload as Record<string, unknown>;
  const existing = typeof body.error === "string" ? body.error : null;
  return {
    ...body,
    stale: true,
    error: existing && existing !== note ? `${existing}; ${note}` : note,
  };
}

/** Backend snapshot JSON, else the committed seed marked stale, else null. */
export async function loadScreenPayload(
  slug: ScreenSlug,
  options?: { timeoutMs?: number },
): Promise<unknown> {
  const upstream = await fetchUpstream(slug, options?.timeoutMs ?? UPSTREAM_TIMEOUT_MS);
  if (upstream !== null) return upstream;
  const seed = await readSeed(slug);
  return seed === null ? null : withStale(seed, "serving last-good snapshot");
}

/** S&P 1500 snapshot, else S&P 500, read per request; null when neither has rows. */
export async function loadScreenSnapshot(): Promise<LoadedSnapshot | null> {
  await connection();
  for (const slug of ["sp1500-oe-yield", "sp500-oe-yield"] as const) {
    const raw = await loadScreenPayload(slug);
    const snap = parseSectorSnapshot(raw);
    if (snap && snap.rows.length > 0) return { raw, snap };
  }
  return null;
}
