import Script from "next/script";
import { ga4InitScript } from "../../lib/ga4";

export function GoogleAnalytics() {
  return (
    <Script id="ga4-init" strategy="afterInteractive">
      {ga4InitScript()}
    </Script>
  );
}
