import { proxyToBackend } from "../../lib/backendProxy";

export const dynamic = "force-dynamic";

export async function GET(request) {
  return proxyToBackend(request, "health");
}
