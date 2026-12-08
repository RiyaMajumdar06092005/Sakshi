import { NextResponse } from "next/server";

const FALLBACK_BACKEND_URL = "http://127.0.0.1:8000";

function getBackendBaseUrl() {
  const raw = process.env.BACKEND_URL || FALLBACK_BACKEND_URL;
  return raw.endsWith("/") ? raw : `${raw}/`;
}

/**
 * Forward an incoming Next.js request at runtime to the internal Django service
 * resolved via Vercel's BACKEND_URL service binding.
 */
export async function proxyToBackend(request, targetPathname) {
  const baseUrl = getBackendBaseUrl();
  const incomingUrl = new URL(request.url);
  const relativePath = targetPathname.replace(/^\/+/, "");
  const targetUrl = new URL(relativePath, baseUrl);
  targetUrl.search = incomingUrl.search;

  const headers = new Headers();
  const forwardHeaders = ["authorization", "content-type", "accept"];
  for (const name of forwardHeaders) {
    const val = request.headers.get(name);
    if (val) headers.set(name, val);
  }

  const method = request.method.toUpperCase();
  const body =
    method === "GET" || method === "HEAD"
      ? undefined
      : await request.arrayBuffer();

  try {
    const upstream = await fetch(targetUrl, {
      method,
      headers,
      body,
      cache: "no-store",
    });

    const responseHeaders = new Headers();
    const contentType = upstream.headers.get("content-type");
    if (contentType) {
      responseHeaders.set("content-type", contentType);
    }

    return new NextResponse(await upstream.arrayBuffer(), {
      status: upstream.status,
      headers: responseHeaders,
    });
  } catch {
    return NextResponse.json(
      { error: "Backend service unavailable." },
      { status: 502 }
    );
  }
}
