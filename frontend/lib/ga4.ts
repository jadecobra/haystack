/** GA4 for longmuch.com only. Measurement ID is Jacob's property. */

export const GA_MEASUREMENT_ID = "G-RBK1ZGN2HX";

/** Production hostname. Previews, *.vercel.app, and localhost stay untagged. */
export const GA_HOSTNAME = "longmuch.com";

export function shouldLoadGa4(hostname: string): boolean {
  return hostname === GA_HOSTNAME;
}

export function gtagScriptSrc(measurementId: string = GA_MEASUREMENT_ID): string {
  return `https://www.googletagmanager.com/gtag/js?id=${measurementId}`;
}

/** Inline boot script gated by GA_HOSTNAME. Enhanced Measurement tracks SPA route changes. */
export function ga4InitScript(): string {
  return [
    `if (window.location.hostname === ${JSON.stringify(GA_HOSTNAME)}) {`,
    `  var loader = document.createElement("script");`,
    `  loader.src = ${JSON.stringify(gtagScriptSrc())};`,
    `  loader.async = true;`,
    `  document.head.appendChild(loader);`,
    `  window.dataLayer = window.dataLayer || [];`,
    `  function gtag(){dataLayer.push(arguments);}`,
    `  window.gtag = gtag;`,
    `  gtag("js", new Date());`,
    `  gtag("config", ${JSON.stringify(GA_MEASUREMENT_ID)});`,
    `}`,
  ].join("\n");
}

export const VERCEL_APP_HOST = "longmuch.vercel.app";

/** 308 the production *.vercel.app alias to the apex. Preview hosts are unchanged. */
export function vercelAppRedirect() {
  return {
    source: "/:path*",
    has: [{ type: "host" as const, value: VERCEL_APP_HOST }],
    destination: "https://longmuch.com/:path*",
    permanent: true,
  };
}
