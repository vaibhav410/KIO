import { SignUp } from "@clerk/nextjs";
import Link from "next/link";

import { AuthSplit } from "@/components/auth/auth-split";
import { embeddedClerkAppearance } from "@/components/auth/clerk-appearance";

export const metadata = { title: "Create account" };

export default function SignUpPage() {
  return (
    <AuthSplit
      title="Create your KIO account"
      subtitle="Connect GitHub next, add a repository, review with context."
      footer={
        <>
          Already have an account?{" "}
          <Link href="/sign-in" className="font-medium text-ink underline underline-offset-4 hover:text-primary">
            Sign in
          </Link>
        </>
      }
    >
      <SignUp appearance={embeddedClerkAppearance} />
    </AuthSplit>
  );
}
