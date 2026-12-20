# 0004. Decide abstention before the model call, with one message

**Status:** accepted

## Context

When the reader can't see the answer, the reply itself can leak. "That's in a restricted
document" confirms that the document exists. A model asked to answer from weak context may also
guess, and a confident guess about a restricted topic is still a disclosure if it happens to be
right.

## Decision

- After reranking, if the best visible passage scores below `MIN_RERANK_SCORE` (−7.0), the
  assistant abstains without calling a model.
- An answer that names an identifier (a control ID such as AC-7, a FAR clause, an incident number)
  only answers from passages that mention that identifier. Otherwise, asking about IR-2026-014
  without clearance would return the nearest NIST incident-response text, which reads like an
  answer.
- Every abstention returns the same text, whether the answer doesn't exist or exists in documents
  the reader can't open: "I couldn't find an answer to that in the documents available to you."
- Without a recorded model answer in replay mode, the assistant answers extractively. It quotes
  the most relevant source paragraphs, each cited, at $0. The UI labels which of the three modes
  produced each answer.

## Consequences

- The eval's calibration table sweeps the threshold. At −7.0 none of the 89 answerable questions
  is refused, and 2 of the 6 unanswerable questions are answered from loosely related passages
  that the reader is cleared to see. The rerank scores of answerable and
  unanswerable questions overlap, so no single threshold separates them perfectly; the identifier
  rule handles the most common case.
- A reader cleared for the answer and one who isn't get the same response for a question about an
  unknown incident and for a question about a restricted one. The persona compare view shows this.

## Alternatives considered

- **Let the model decide.** The system prompt does tell it to reply with a fixed no-answer token
  when the passages don't answer the question, which the API turns into the same message. A
  pre-model gate is deterministic and testable, and it saves the call.
- **Tell the user access is restricted.** More helpful, and it leaks existence. A production
  deployment could route such questions to an access-request flow without revealing the match.
