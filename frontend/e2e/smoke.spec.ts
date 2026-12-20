import { expect, type Page, test } from "@playwright/test";

const ABSTAIN = "I couldn't find an answer to that in the documents available to you.";

async function asPersona(page: Page, username: string, path = "/") {
  await page.addInitScript((u) => window.localStorage.setItem("secure-rag.persona", u), username);
  await page.goto(path);
}

test("an engineer gets a cited answer and can open its source", async ({ page }) => {
  await asPersona(page, "engineer");
  await expect(page.getByRole("note").first()).toHaveText("CORVANE INTERNAL // ENGINEERING");
  await page.getByLabel("Question").fill("How many failed sign-in attempts lock a Corvane account?");
  await page.getByRole("button", { name: "Ask" }).click();
  const conversation = page.getByRole("region", { name: "Conversation" });
  await expect(conversation).toContainText("10 consecutive failed sign-in attempts");
  await expect(conversation).toContainText("statements cited");
  await page
    .getByRole("button", { name: /^Source 1: Authentication Standard/ })
    .first()
    .click();
  const drawer = page.getByRole("dialog");
  await expect(drawer).toContainText("Authentication Standard");
  await expect(drawer.getByRole("note")).toHaveText("CORVANE INTERNAL");
});

test("a contractor asking the same question gets the standard reply", async ({ page }) => {
  await asPersona(page, "contractor");
  await expect(page.getByRole("note").first()).toHaveText("CORVANE PUBLIC");
  await page.getByLabel("Question").fill("How many failed sign-in attempts lock a Corvane account?");
  await page.getByRole("button", { name: "Ask" }).click();
  const conversation = page.getByRole("region", { name: "Conversation" });
  await expect(conversation).toContainText(/statements cited|couldn't find/);
  await expect(conversation).not.toContainText("10 consecutive");
});

test("the persona menu switches access", async ({ page }) => {
  await asPersona(page, "engineer");
  await page.getByRole("button", { name: "Switch persona" }).click();
  await page.getByRole("menuitem", { name: /Elena Ortiz/ }).click();
  await expect(page.getByRole("note").first()).toHaveText(
    "CORVANE RESTRICTED // SECURITY / ENGINEERING // IR-2026-014",
  );
});

test("compare shows the incident cause only to the cleared persona", async ({ page }) => {
  await asPersona(page, "engineer", "/compare");
  await page.getByRole("button", { name: "Ask 3 personas" }).click();
  const ciso = page.getByRole("region", { name: "Answer for Elena Ortiz" });
  await expect(ciso).toContainText("Root cause");
  for (const name of ["Dana Whitfield", "Tom Becker"]) {
    const col = page.getByRole("region", { name: `Answer for ${name}` });
    await expect(col).toContainText(ABSTAIN);
    await expect(col).not.toContainText("Root cause");
  }
});

test("documents, evaluation and admin pages load", async ({ page }) => {
  await asPersona(page, "admin", "/documents");
  await expect(page.getByRole("heading", { name: "Documents" })).toBeVisible();
  await expect(page.getByText(/You can open \d+ documents/)).toBeVisible();
  await page.getByRole("link", { name: "Evaluation" }).click();
  await expect(page.getByText("leaks across all probes")).toBeVisible();
  await page.getByRole("link", { name: "Admin" }).click();
  await expect(page.getByRole("heading", { name: "Corpus by marking" })).toBeVisible();
});

test("a document the persona can't open looks like one that doesn't exist", async ({ page }) => {
  await asPersona(page, "contractor", "/documents/00000000-0000-0000-0000-000000000000");
  await expect(page.getByRole("heading", { name: "Document not found" })).toBeVisible();
});
