import Link from "next/link";

import { KioMark } from "@/components/layout/kio-mark";
import { Button } from "@/components/ui/shadcn-button";

export const metadata = { title: "Page not found" };

export default function NotFound() {
  return (
    <main className="relative flex min-h-screen flex-col items-center justify-center overflow-hidden px-6 text-center">
      <div className="absolute inset-0 grid-pattern opacity-50" aria-hidden="true" />
      <div className="relative z-10 flex flex-col items-center">
        <Link href="/" aria-label="KIO home" className="mb-10 text-2xl">
          <KioMark />
        </Link>
        <p className="font-mono text-xs tracking-widest text-primary">{"// 404 · NO SUCH ROUTE"}</p>
        <h1 className="mt-4 text-4xl tracking-tight lg:text-5xl">This page is not in the graph.</h1>
        <p className="mt-4 max-w-md text-muted-foreground">
          The link may be old or mistyped. Nothing on your account or your repositories was affected.
        </p>
        <div className="mt-10 flex flex-col items-center gap-3 sm:flex-row">
          <Button size="lg" className="h-11 bg-foreground px-6 text-sm font-medium text-background hover:bg-foreground/90" asChild>
            <Link href="/">Back to home</Link>
          </Button>
          <Button size="lg" variant="outline" className="h-11 border-border bg-transparent px-6 text-sm font-medium hover:bg-secondary/50" asChild>
            <Link href="/explore">Explore a public repo</Link>
          </Button>
        </div>
      </div>
    </main>
  );
}
