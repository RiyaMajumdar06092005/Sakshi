import { proxyToBackend } from "../../../lib/backendProxy";

export const dynamic = "force-dynamic";

async function handler(request, context) {
  const params = await context.params;
  const segments = Array.isArray(params?.path) ? params.path : [];
  const targetPathname = `api/${segments.join("/")}`;
  return proxyToBackend(request, targetPathname);
}

export { handler as GET, handler as POST, handler as PUT, handler as PATCH, handler as DELETE };
