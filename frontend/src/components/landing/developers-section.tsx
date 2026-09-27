"use client";

import { Check, Copy } from "lucide-react";
import { useState } from "react";

import { highlightLine } from "@/components/landing/highlight";
import { API_URL } from "@/lib/api";

const codeExamples = [
  {
    label: "Review",
    code: `// generate a review draft for a PR
const res = await fetch(\`\${KIO}/api/pr/review\`, {
  method: 'POST',
  headers: { Authorization: \`Bearer \${clerkToken}\` },
  body: JSON.stringify({ repo_id, pr_number: 412 })
})
const { review_id, status } = await res.json()
// status: 'draft' - nothing is posted until you approve`,
  },
  {
    label: "Findings",
    code: `const { findings } = await kio.get(
  \`/api/pr/\${review_id}/findings\`
)

for (const f of findings) {
  console.log(f.severity, f.file_path, f.line_number)
  console.log(f.explanation.why)
  console.log(f.needs_verification ? 'verify first' : 'evidence ok')
}`,
  },
  {
    label: "Verify",
    code: `// your click, never automatic
const fix = await kio.post('/api/pr/fix', { finding_id })

const result = await kio.post('/api/pr/verify', {
  fix_id: fix.id
})
// result.verification_status: PASS | PARTIAL | FAIL | NEEDS_MANUAL
// result.tests_run / tests_passed / tests_failed`,
  },
];

const features = [
  { title: "OpenAPI from the code", description: "Every endpoint documented at /docs. Shapes are stable; breaking changes go to /api/v2." },
  { title: "One error envelope", description: "{ error: { code, message, details } } with proper status codes. 503s carry Retry-After." },
  { title: "Async by contract", description: "Anything that may exceed 10s returns 202 + job id. Poll job status; never block." },
  { title: "Deterministic verdicts", description: "Same evidence, same verdict. No model confidence ever decides PASS or FAIL." },
];

export function DevelopersSection() {
  const [activeTab, setActiveTab] = useState(0);
  const [copied, setCopied] = useState(false);
  const active = codeExamples[activeTab] ?? codeExamples[0]!;

  const handleCopy = () => {
    void navigator.clipboard.writeText(active.code);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <section id="developers" className="relative py-32 overflow-hidden">
      <div className="max-w-7xl mx-auto px-6 lg:px-8">
        <div className="grid lg:grid-cols-2 gap-16 items-start">
          <div>
            <p className="text-sm font-mono text-primary mb-3">{"// FOR DEVELOPERS"}</p>
            <h2 className="text-3xl lg:text-5xl tracking-tight mb-6 text-balance">
              An API you can read
              <br />
              in one sitting.
            </h2>
            <p className="text-lg text-muted-foreground mb-10 leading-relaxed">
              Routers are I/O only, services hold the logic, and every capability is a plain HTTP endpoint you
              can call from anything.
            </p>
            <div className="grid gap-6">
              {features.map((f) => (
                <div key={f.title} className="flex gap-4">
                  <div className="w-1 bg-primary/30 rounded-full shrink-0" />
                  <div>
                    <h3 className="font-medium mb-1">{f.title}</h3>
                    <p className="text-sm text-muted-foreground">{f.description}</p>
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* min-w-0: without it this grid item grows to the code block's min-content width. */}
          <div className="min-w-0 lg:sticky lg:top-32">
            <div className="rounded-xl overflow-hidden bg-card border border-border card-shadow">
              <div className="flex items-center gap-1 p-2 border-b border-border bg-secondary/30">
                {/* The tabs scroll on a narrow screen so Copy stays reachable beside them. */}
                <div className="flex min-w-0 flex-1 gap-1 overflow-x-auto">
                  {codeExamples.map((ex, idx) => (
                    <button
                      key={ex.label}
                      type="button"
                      onClick={() => setActiveTab(idx)}
                      className={`shrink-0 px-3 py-1.5 text-xs font-mono rounded-md transition-colors ${
                        activeTab === idx ? "bg-card text-foreground" : "text-muted-foreground hover:text-foreground"
                      }`}
                    >
                      {ex.label}
                    </button>
                  ))}
                </div>
                <button type="button" onClick={handleCopy} className="shrink-0 p-2 text-muted-foreground hover:text-foreground transition-colors" aria-label="Copy code">
                  {copied ? <Check className="w-4 h-4 text-green-500" /> : <Copy className="w-4 h-4" />}
                </button>
              </div>

              <div className="p-6 font-mono text-sm overflow-x-auto">
                <pre className="text-muted-foreground">
                  <code>
                    {active.code.split("\n").map((line, i) => (
                      <div key={i} className="leading-relaxed">
                        <span aria-hidden="true" className="text-muted-foreground/40 select-none w-8 inline-block">{i + 1}</span>
                        <span>{highlightLine(line)}</span>
                      </div>
                    ))}
                  </code>
                </pre>
              </div>

              <div className="border-t border-border p-4 bg-secondary/20">
                <div className="flex items-center gap-2 text-xs font-mono text-muted-foreground mb-2">
                  <span className="text-green-500">$</span>
                  <span>curl -s $KIO/healthz</span>
                </div>
                <div className="text-xs font-mono text-muted-foreground">
                  {'{"status":"ok","checks":{"database":"ok","redis":"ok","clerk":"configured"}}'}
                </div>
              </div>
            </div>

            <div className="mt-6 flex items-center gap-4 text-sm">
              <a href={`${API_URL}/docs`} className="text-primary hover:underline font-mono">
                OpenAPI at /docs
              </a>
              <span className="text-border">|</span>
              <span className="text-muted-foreground font-mono">Python 3.12 · FastAPI · Next.js 15</span>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
