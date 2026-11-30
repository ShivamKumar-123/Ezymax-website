import { NextResponse } from 'next/server';

/**
 * A prize image the owner uploaded in the Back Office. The growth service serves it without a token, but only on
 * the loopback interface and only for an id a competition prize actually carries, so this route is a thin
 * server-side proxy: no token, no client data, nothing but the bytes.
 */
const GROWTH = process.env.COMPETITION_STATUS_URL?.replace(/\/public\/competition$/, '') ?? 'http://127.0.0.1:8101';
const ID = /^[0-9a-f]{24}$/;
const TYPES = new Set(['image/png', 'image/jpeg', 'image/webp']);

export const revalidate = 86400;

export async function GET(_req: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!ID.test(id)) return new NextResponse('Not found', { status: 404 });
  try {
    const r = await fetch(`${GROWTH}/public/competition/media/${id}`, { next: { revalidate } });
    const type = r.headers.get('content-type') ?? '';
    if (!r.ok || !TYPES.has(type.split(';')[0]!.trim())) return new NextResponse('Not found', { status: 404 });
    return new NextResponse(await r.arrayBuffer(), {
      status: 200,
      headers: { 'content-type': type, 'cache-control': 'public, max-age=31536000, immutable' },
    });
  } catch {
    return new NextResponse('Not found', { status: 404 });
  }
}
