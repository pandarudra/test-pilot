import { toNextJsHandler } from "better-auth/next-js";
import { authReady, getAuth } from "@/lib/auth";

export async function GET(request: Request) {
  await authReady();
  return toNextJsHandler(getAuth()).GET(request);
}

export async function POST(request: Request) {
  await authReady();
  return toNextJsHandler(getAuth()).POST(request);
}
