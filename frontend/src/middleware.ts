import { clerkMiddleware, createRouteMatcher } from "@clerk/nextjs/server";

// Clerk = KIO login. GitHub OAuth is a separate, repo-only flow handled by the backend.
const isProtectedRoute = createRouteMatcher([
  "/dashboard(.*)",
  "/repos(.*)",
  "/pulls(.*)",
  "/reviews(.*)",
  "/docs(.*)",
  "/reports(.*)",
  "/settings(.*)",
  "/security(.*)",
]);

export default clerkMiddleware(async (auth, request) => {
  if (isProtectedRoute(request)) {
    await auth.protect();
  }
});

export const config = {
  matcher: [
    // Skip Next.js internals and static files
    "/((?!_next|[^?]*\\.(?:html?|css|js(?!on)|jpe?g|webp|png|gif|svg|ttf|woff2?|ico|csv|docx?|xlsx?|zip|webmanifest)).*)",
    "/(api|trpc)(.*)",
  ],
};
