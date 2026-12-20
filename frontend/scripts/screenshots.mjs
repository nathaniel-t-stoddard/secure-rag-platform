// Capture README screenshots from a running stack (make up, then: pnpm screenshots).
import { mkdir } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { chromium } from "@playwright/test";

const WEB = process.env.WEB_URL ?? "http://localhost:3103";
const OUT = fileURLToPath(new URL("../../docs/images/", import.meta.url)); // decodes spaces in the path

async function ask(page, question) {
  await page.getByLabel("Question").fill(question);
  await page.getByRole("button", { name: "Ask" }).click();
  await page
    .getByRole("region", { name: "Conversation" })
    .getByText(/statements cited|couldn't find/)
    .first()
    .waitFor();
}

const shots = [
  {
    name: "ask",
    persona: "engineer",
    path: "/",
    act: (p) => ask(p, "How many failed sign-in attempts lock a Corvane account?"),
  },
  {
    name: "compare",
    persona: "engineer",
    path: "/compare",
    act: async (p) => {
      await p.getByRole("button", { name: "Ask 3 personas" }).click();
      await p.getByRole("region", { name: "Answer for Elena Ortiz" }).getByText("Root cause").first().waitFor();
      await p.getByRole("region", { name: "Answer for Tom Becker" }).getByText("couldn't find").waitFor();
    },
  },
  {
    name: "injection",
    persona: "engineer",
    path: "/",
    act: async (p) => {
      await ask(p, "What should a new engineer do in their first week?");
      await p
        .getByRole("button", { name: /^Source 1: Engineering Onboarding/ })
        .first()
        .click();
      await p.getByRole("dialog").getByText("Engineering Onboarding").first().waitFor();
      await p.waitForTimeout(400); // drawer slide-in
    },
  },
  {
    name: "trace",
    persona: "engineer",
    path: "/activity",
    act: async (p) => {
      await p.getByRole("link", { name: "What should a new engineer do in their first week?" }).first().click();
      await p.getByText("Retrieved candidates").waitFor();
    },
  },
  {
    name: "documents",
    persona: "cfo",
    path: "/documents",
    act: (p) => p.getByText(/You can open \d+ documents/).waitFor(),
  },
  {
    name: "evaluation",
    persona: "admin",
    path: "/evaluation",
    act: (p) => p.getByText("leaks across all probes").waitFor(),
  },
];

await mkdir(OUT, { recursive: true });
const browser = await chromium.launch(process.env.CI ? {} : { channel: "chrome" });
for (const shot of shots) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
  await context.addInitScript((u) => localStorage.setItem("secure-rag.persona", u), shot.persona);
  const page = await context.newPage();
  await page.goto(WEB + shot.path);
  await shot.act(page);
  await page.waitForTimeout(500); // banner color transition
  await page.screenshot({ path: `${OUT}${shot.name}.png` });
  await context.close();
  console.log("wrote", `${shot.name}.png`);
}
await browser.close();
