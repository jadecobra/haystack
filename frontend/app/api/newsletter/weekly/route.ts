import { loadScreenPayload } from "@/app/utils/screen-snapshot";
import { handleWeeklyBroadcastRequest } from "@/lib/weeklyBroadcast";

export const dynamic = "force-dynamic";

export async function GET(request: Request): Promise<Response> {
  return handleWeeklyBroadcastRequest(request, {
    loadSnapshot: () => loadScreenPayload("sp500-oe-yield"),
  });
}
