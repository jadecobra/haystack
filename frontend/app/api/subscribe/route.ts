import { handleSubscribeRequest } from "@/lib/subscribe";

export async function POST(request: Request): Promise<Response> {
  return handleSubscribeRequest(request);
}
