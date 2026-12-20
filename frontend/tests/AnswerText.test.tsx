import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AnswerText } from "@/components/answer/AnswerText";
import type { Citation } from "@/lib/types";

const c = (n: number, chunkId: number): Citation => ({
  type: "search_result_location",
  n,
  chunkId,
  documentTitle: `Doc ${n}`,
  locator: "S1",
});

describe("AnswerText", () => {
  it("shows one reference per source per sentence and opens the cited passage", () => {
    const onCite = vi.fn();
    render(
      <AnswerText
        blocks={[
          { text: "Accounts lock after 10 attempts.", citations: [c(1, 11), c(1, 11), c(2, 22)] },
          { text: " Unlock takes 30 minutes.", citations: [c(1, 11)] },
        ]}
        onCite={onCite}
      />,
    );
    const refs = screen.getAllByRole("button");
    expect(refs.map((b) => b.textContent)).toEqual(["1", "2", "1"]);
    fireEvent.click(screen.getByRole("button", { name: "Source 2: Doc 2, S1" }));
    expect(onCite).toHaveBeenCalledWith(22);
  });
});
