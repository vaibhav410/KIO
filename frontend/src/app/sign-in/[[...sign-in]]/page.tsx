import { SignIn } from "@clerk/nextjs";
import Link from "next/link";

import { AuthSplit } from "@/components/auth/auth-split";
import { embeddedClerkAppearance } from "@/components/auth/clerk-appearance";

export const metadata = { title: "Sign in" };

export default function SignInPage() {
  return (
    <AuthSplit
      title="Sign in to KIO"
      subtitle="Welcome back, let's start reviewing."
      footer={
        <>
          New to KIO?{" "}
          <Link href="/sign-up" className="font-medium text-ink underline underline-offset-4 hover:text-primary">
            Create an account
          </Link>
        </>
      }
    >
      <SignIn appearance={embeddedClerkAppearance} />
    </AuthSplit>
  );
}
