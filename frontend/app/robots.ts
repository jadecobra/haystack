import type { MetadataRoute } from 'next';
import { SITE_ORIGIN } from '@/lib/tickerSeo';

export default function robots(): MetadataRoute.Robots {
  return {
    rules: { userAgent: '*', allow: '/', disallow: '/design' },
    sitemap: `${SITE_ORIGIN}/sitemap.xml`,
  };
}
