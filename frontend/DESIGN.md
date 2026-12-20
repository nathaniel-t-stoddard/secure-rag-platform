# Design

Corvane Assistant is the question desk for a fictional federal contractor's policies, standards and
contracts, and for the public NIST and FAR text they rest on. An engineer, an HR partner, the CFO and
a subcontractor's staff all ask it questions. Each gets an answer built only from documents they are
cleared to read, with every sentence pointing at its source. The interface has two jobs: make the
answer easy to check, and make the access model visible. Who you are, what you can see, and why a
question went unanswered should all be clear.

The design borrows from marked documents. In a contractor's document system every page carries a
banner with the highest marking it may show, and every paragraph carries a portion mark. The
assistant does the same: the page banner shows the reader's access, and every source carries its own
mark.

## Principles

- **The banner is the reader's access.** Top and bottom of every page, in the color of the persona's
  clearance, naming its departments. Switching persona changes it, and it is the only animated element.
- **Every source is marked.** A portion mark (P, I, C, R) and its departments sit on every cited source,
  in the answer, the source list and the viewer.
- **Withheld means invisible.** The interface never counts, names or hints at documents the reader
  can't open. A forbidden question and a question with no answer get the same reply, word for word.
- **Document type for documents, interface type for the interface.** Answers and passages are set in a
  reading serif at a comfortable measure. Controls, tables and figures use a hyperlegible sans.
- **Show the machinery to those who ask.** Scores, ranks, timings and grounding checks sit one click
  away (source list, Activity), never in the way of reading the answer.

## Color

| Token                | Hex                   | Role                                                       |
| -------------------- | --------------------- | ---------------------------------------------------------- |
| `ground`             | `#e9ecea`             | Frame and page background (graphite with a trace of green) |
| `page`               | `#ffffff`             | Reading surfaces: the conversation, sources, tables        |
| `ink` / `ink-soft`   | `#17201c` / `#4d5852` | Text; secondary text (7.9:1 and 6.3:1 on `ground`)         |
| `hair`               | `#cfd5d1`             | Rules and borders                                          |
| `ref` / `ref-wash`   | `#1a5a8a` / `#e3eef7` | Citation numerals and links; the highlighted cited passage |
| `flag` / `flag-wash` | `#7d5200` / `#f7eed8` | Removed instructions and redacted personal data            |
| `public`             | `#2d6a3e`             | PUBLIC marking                                             |
| `internal`           | `#2f4f6f`             | INTERNAL marking                                           |
| `confidential`       | `#6a3d8f`             | CONFIDENTIAL marking                                       |
| `restricted`         | `#9b1d2a`             | RESTRICTED marking                                         |

Each marking color has a light wash for portion chips. Markings always carry their word or letter;
color is never the only signal. White on every marking color is at least 6:1.

## Type

- **Atkinson Hyperlegible Next** (Braille Institute) for the interface, tables and figures, with
  tabular numerals where numbers line up.
- **Literata** for answers, quoted passages and document text: 17 px, line height 1.6, measure under
  70 characters.
- Scale on a 15 px base: 12.5, 13.5, 15, 17, 21, 27.
- Capitals and letter-spacing appear only in banners and portion marks, as in real markings. No
  monospace, no all-caps labels elsewhere.

## Layout

```
+----------------------------------------------------------------------------------+
|                    CORVANE INTERNAL // ENGINEERING   (reader's banner)            |
+----------------------------------------------------------------------------------+
| Corvane Assistant   Ask  Compare  Documents  Activity  Evaluation  Admin   [persona]|
+-----------------------------------------------+----------------------------------+
| Conversation (serif, 68ch)                    | Sources for this answer          |
|  question                                     |  1  (I) Authentication Standard  |
|  answer with superscript references [1][2]    |     Account lockout    6.1        |
|                                               |  2  (P) NIST SP 800-53, AC-7     |
| [ask box]                                     |  retrieval stages bar            |
+-----------------------------------------------+----------------------------------+
|                    CORVANE INTERNAL // ENGINEERING                                |
+----------------------------------------------------------------------------------+
```

Compare puts two to four personas side by side, each column under its own banner. Source passages
open in a side drawer under the document's banner. Tables are ruled rows, not cards. Radius is 3 px
on controls and 0 on banners and pages.

## Motion

The banner's color eases over 400 ms when the persona changes; answers appear as they stream. Nothing
else moves on its own. `prefers-reduced-motion` removes both transitions.
