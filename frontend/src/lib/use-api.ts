"use client";

import { useAuth } from "@clerk/nextjs";
import { useCallback } from "react";

import { apiRequest, type RequestOptions } from "@/lib/api";

/** Client Component fetcher: resolves a fresh Clerk token per call. */
export function useApi() {
  const { getToken } = useAuth();
  const request = useCallback(
    async <T,>(path: string, options: Omit<RequestOptions, "token"> = {}): Promise<T> => {
      const token = await getToken();
      return apiRequest<T>(path, { ...options, token });
    },
    [getToken],
  );
  return { request };
}
