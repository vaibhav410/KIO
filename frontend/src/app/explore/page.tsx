import { Explorer } from "@/components/explore/explorer";
import { FooterSection } from "@/components/landing/footer-section";
import { Navigation } from "@/components/landing/navigation";
import { WarmupBanner } from "@/components/layout/warmup-banner";

export const metadata = { title: "Open-source explorer", alternates: { canonical: "/explore" } };
export const dynamic = "force-dynamic";

export default async function ExplorePage({ searchParams }: { searchParams: Promise<{ repo?: string }> }) {
  const { repo } = await searchParams;
  return (
    <main className="relative min-h-screen">
      <Navigation />
      <div className="mx-auto max-w-7xl px-6 pb-24 pt-28 lg:px-8">
        {/*
          Visitors often land here straight from a shared link, with the free backend asleep.
          The banner starts waking it the moment the page opens and says so, instead of the
          first search failing.
        */}
        <WarmupBanner className="mb-6 rounded-lg border" />
        <p className="font-mono text-xs tracking-widest text-primary">{"// OPEN-SOURCE EXPLORER"}</p>
        <h1 className="mt-3 text-4xl tracking-tight lg:text-5xl">Any public repo, mapped.</h1>
        <p className="mt-3 max-w-2xl text-muted-foreground">
          Structure, tech stack, an interactive mind map you can download, and open issues tagged by difficulty.
          Public repositories only - nothing is written anywhere.
        </p>
        <div className="mt-8">
          <Explorer initialRepo={repo} />
        </div>
      </div>
      <FooterSection />
    </main>
  );
}
