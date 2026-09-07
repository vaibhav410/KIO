import "server-only";

import { auth } from "@clerk/nextjs/server";

import { apiRequest, type RequestOptions } from "@/lib/api";

/** Server Component fetcher: attaches the Clerk session token for the current request. */
export async function serverApi<T>(path: string, options: Omit<RequestOptions, "token"> = {}): Promise<T> {
  const { getToken } = await auth();
  const token = await getToken();
  return apiRequest<T>(path, { ...options, token });
}
