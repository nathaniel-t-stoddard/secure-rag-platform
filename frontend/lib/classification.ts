import type { Classification, Persona } from "./types";

export const CLASSIFICATIONS: Classification[] = ["PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED"];
export const RANK: Record<Classification, number> = { PUBLIC: 0, INTERNAL: 1, CONFIDENTIAL: 2, RESTRICTED: 3 };
export const LETTER: Record<Classification, string> = {
  PUBLIC: "P",
  INTERNAL: "I",
  CONFIDENTIAL: "C",
  RESTRICTED: "R",
};
export const LABEL: Record<Classification, string> = {
  PUBLIC: "Public",
  INTERNAL: "Internal",
  CONFIDENTIAL: "Confidential",
  RESTRICTED: "Restricted",
};
export const DEPARTMENTS = ["ENGINEERING", "HR", "FINANCE", "LEGAL", "CONTRACTS", "SECURITY"] as const;
export function departmentName(d: string): string {
  return d === "HR" ? "HR" : d.charAt(0) + d.slice(1).toLowerCase();
}

/** Tailwind classes for a marking: solid (banners) and wash (portion marks). */
export const SOLID: Record<Classification, string> = {
  PUBLIC: "bg-public text-white",
  INTERNAL: "bg-internal text-white",
  CONFIDENTIAL: "bg-confidential text-white",
  RESTRICTED: "bg-restricted text-white",
};
export const WASH: Record<Classification, string> = {
  PUBLIC: "bg-public-wash text-public",
  INTERNAL: "bg-internal-wash text-internal",
  CONFIDENTIAL: "bg-confidential-wash text-confidential",
  RESTRICTED: "bg-restricted-wash text-restricted",
};

/** The page banner: the highest marking this reader may see, then their compartments. */
export function bannerText(p: Pick<Persona, "clearance" | "departments" | "needToKnow">): string {
  const parts = [`CORVANE ${p.clearance}`];
  if (p.clearance !== "PUBLIC" && p.departments.length > 0) parts.push(p.departments.join(" / "));
  if (p.needToKnow.length > 0) parts.push(p.needToKnow.map((g) => g.toUpperCase()).join(" / "));
  return parts.join(" // ");
}

/** A portion mark, e.g. "C" with "HR, FINANCE" beside it; public sources have no compartments. */
export function portion(classification: Classification, departments: string[], needToKnow?: string | null) {
  const compartments = [...departments, ...(needToKnow ? [needToKnow] : [])];
  return { letter: LETTER[classification], compartments };
}

export function sourceLabel(sourceType: string): string {
  return { nist: "NIST SP 800-53", far: "FAR", company: "Corvane", upload: "Uploaded" }[sourceType] ?? sourceType;
}
