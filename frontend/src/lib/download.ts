import type { RequestOptions } from "@/lib/api";

type Requester = <T>(path: string, options?: Omit<RequestOptions, "token">) => Promise<T>;

/**
 * Export endpoints require the Clerk bearer token, so a plain link cannot fetch them.
 * Pull the bytes with the authenticated client, then hand the browser a blob to save.
 */
export async function downloadExport(
  request: Requester,
  path: string,
  filename: string,
): Promise<void> {
  const blob = await request<Blob>(path, { blob: true });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}
