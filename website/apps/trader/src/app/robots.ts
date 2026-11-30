import type { MetadataRoute } from 'next';
import { SITE_URL } from '@/lib/brand';

export default function robots(): MetadataRoute.Robots {
  return {
    // the competition's terms are reached from the homepage line and the Client Area, never from a search result
    rules: [{ userAgent: '*', allow: '/', disallow: ['/api/', '/auth/', '/trading-competition/'] }],
    sitemap: `${SITE_URL}/sitemap.xml`,
    host: SITE_URL,
  };
}
