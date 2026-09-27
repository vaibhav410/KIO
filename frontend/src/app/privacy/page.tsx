import { FooterSection } from "@/components/landing/footer-section";
import { Navigation } from "@/components/landing/navigation";
import { GITHUB_URL } from "@/lib/brand";

export const metadata = {
  title: "Privacy",
  description: "What KIO stores, what it sends to AI models, and what it will never do with your repositories.",
  alternates: { canonical: "/privacy" },
};

/**
 * Every statement here describes what the code actually does (backend/app/services and
 * models). If the behaviour changes, this page changes with it.
 */
const sections: { title: string; body: string[] }[] = [
  {
    title: "What KIO stores",
    body: [
      "Your account: the email address and display name from your sign-in, handled by Clerk. You can sign in with email or Google.",
      "Your GitHub connection: an access token, encrypted at rest before it is saved. It is never written to logs, never sent to an AI model and never sent to your browser.",
      "What KIO produces for you: repository analyses (file structure, symbols, import graph), review findings, proposed fix diffs, verification results, generated docs and reports.",
      "An audit log of actions such as connecting GitHub, approving a fix or posting a review.",
    ],
  },
  {
    title: "What is sent to AI models",
    body: [
      "To review a pull request, KIO sends the changed code and the related files its repository graph selects (tests, imports, callers), capped at roughly 12K tokens per call.",
      "Those calls go to third-party model providers: OpenRouter, Groq and Google Gemini, tried in that order when one is unavailable. Their own terms govern how they handle requests.",
      "GitHub tokens, your email and other account data are never part of a prompt.",
    ],
  },
  {
    title: "What KIO does with your repositories",
    body: [
      "Connecting GitHub asks for the repo, read:user and read:org scopes, because reviewing a private repository requires reading it.",
      "KIO writes to GitHub only after you approve that specific action: posting a review comment, or pushing a fix to a new kio/fix-* branch and opening a pull request from it. It never writes to your default branch, never force-pushes and never merges.",
      "Fix verification runs your repository's own test command in a temporary workspace that is deleted afterwards. AI-generated code is never executed on KIO's servers outside that sandbox.",
    ],
  },
  {
    title: "Where it runs",
    body: [
      "Vercel (website), Render (API), Neon (database), Upstash (job locking) and Clerk (sign-in), each on its free tier.",
      "KIO uses no analytics, advertising or tracking scripts. The only cookies are Clerk's sign-in session cookies.",
    ],
  },
  {
    title: "Removing your data",
    body: [
      "Disconnecting GitHub in Settings → Integrations deletes the stored token immediately. You can also revoke KIO at any time from GitHub under Settings → Applications.",
      "To have your account and everything KIO produced for it deleted, open an issue or contact the author through GitHub.",
    ],
  },
];

export default function PrivacyPage() {
  return (
    <main className="relative min-h-screen overflow-x-hidden">
      <Navigation />
      <article className="mx-auto max-w-3xl px-6 pb-24 pt-32 lg:px-8">
        <p className="font-mono text-xs tracking-widest text-primary">{"// PRIVACY"}</p>
        <h1 className="mt-3 text-4xl tracking-tight lg:text-5xl">What happens to your code.</h1>
        <p className="mt-4 text-muted-foreground">
          KIO is an independent project. This page describes exactly what it stores and where your code goes -
          no more, no less.
        </p>
        <div className="mt-14 space-y-12">
          {sections.map((s) => (
            <section key={s.title}>
              <h2 className="text-xl font-semibold tracking-tight">{s.title}</h2>
              <ul className="mt-4 space-y-3">
                {s.body.map((line) => (
                  <li key={line} className="flex gap-3 leading-relaxed text-muted-foreground">
                    <span className="mt-2.5 size-1.5 shrink-0 rounded-full bg-primary" aria-hidden="true" />
                    <span>{line}</span>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
        <p className="mt-14 text-sm text-muted-foreground">
          Questions:{" "}
          <a href={GITHUB_URL} target="_blank" rel="noreferrer" className="text-foreground underline underline-offset-4">
            github.com/vaibhav410
          </a>
        </p>
      </article>
      <FooterSection />
    </main>
  );
}
