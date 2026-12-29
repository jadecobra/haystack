import { loadScreenPayload } from "@/app/utils/screen-snapshot";
import {
  WELCOME_SNAPSHOT_TIMEOUT_MS,
  handleSubscribeRequest,
} from "@/lib/subscribe";

export async function POST(request: Request): Promise<Response> {
  return handleSubscribeRequest(request, {
    loadSnapshot: () =>
      loadScreenPayload("sp500-oe-yield", {
        timeoutMs: WELCOME_SNAPSHOT_TIMEOUT_MS,
      }),
  });
}
