import type { MetadataRoute } from 'next';
import snapshot from '../public/screen/sp1500-oe-yield.json';
import { GICS_SECTORS, sectorHref } from '@/lib/sectorTable';
import { SITE_ORIGIN, screenTickers, sitemapPaths } from '@/lib/tickerSeo';

export default function sitemap(): MetadataRoute.Sitemap {
  const paths = sitemapPaths(GICS_SECTORS.map(sectorHref), screenTickers(snapshot.rows));
  return paths.map((path) => ({ url: `${SITE_ORIGIN}${path === '/' ? '' : path}` }));
}
