import type { Appearance } from "@clerk/types";

/**
 * Blend Clerk's hosted form into the KIO auth panel. Style objects (not class names) are used
 * because Clerk's injected CSS outranks utility classes.
 */
export const embeddedClerkAppearance: Appearance = {
  elements: {
    rootBox: { width: "100%" },
    cardBox: { width: "100%", boxShadow: "none", border: "none" },
    card: { backgroundColor: "transparent", boxShadow: "none", padding: 0, border: "none" },
    header: { display: "none" },
    footer: { display: "none" },
    socialButtonsBlockButton: { backgroundColor: "#1A181D", borderColor: "#2F2B35", color: "#FFFFFF" },
    formFieldInput: { backgroundColor: "#1A181D", borderColor: "#2F2B35" },
    formButtonPrimary: { backgroundColor: "#30A46C", color: "#1A181D", fontWeight: 600 },
    dividerLine: { backgroundColor: "#2F2B35" },
    dividerText: { color: "#B5B2B9" },
  },
};
