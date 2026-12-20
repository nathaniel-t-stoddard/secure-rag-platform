export type Classification = "PUBLIC" | "INTERNAL" | "CONFIDENTIAL" | "RESTRICTED";
export type RetrievalMode = "dense" | "keyword" | "hybrid" | "hybrid_rerank";

export interface Persona {
  username: string;
  displayName: string;
  title: string;
  clearance: Classification;
  departments: string[];
  needToKnow: string[];
  roles: string[];
}

export interface Source {
  n: number;
  chunkId: number;
  documentId: string;
  documentTitle: string;
  sourceType: string;
  sectionKey: string;
  locator: string;
  heading: string;
  classification: Classification;
  departments: string[];
  needToKnow: string | null;
  denseRank: number | null;
  keywordRank: number | null;
  fused: number;
  rerankScore: number | null;
  injectionRemoved: number;
  piiRedacted: Record<string, number>;
  text: string;
}

export interface Citation {
  type: string;
  cited_text?: string;
  n: number | null;
  chunkId: number | null;
  documentTitle: string | null;
  locator: string | null;
}

export interface AnswerBlock {
  text: string;
  citations: Citation[];
}

export interface Grounding {
  claims: number;
  citedClaims: number;
  citedRatio: number;
  unsupportedNumbers: string[];
  grounded: boolean;
}

export type AnswerMode = "model" | "extractive" | "abstained";

export interface FinalAnswer {
  answerMode: AnswerMode;
  replayed: boolean;
  abstained: boolean;
  blocks: AnswerBlock[];
  grounding: Grounding | null;
  model: string | null;
  usage: Record<string, number>;
  costUsd: number;
  recordedCostUsd: number;
  timings: Record<string, number | null>;
  replayKey: string;
  traceId: string | null;
}

export interface RetrievalEvent {
  sources: Source[];
  timings: Record<string, number>;
  mode: RetrievalMode;
}

export type ChatEvent =
  | { event: "retrieval"; data: RetrievalEvent }
  | { event: "text"; data: { index: number; text: string } }
  | { event: "citation"; data: { index: number; citation: Citation } }
  | { event: "final"; data: FinalAnswer }
  | { event: "error"; data: { message: string; type?: string } };

export interface DocumentRow {
  documentId: string;
  sourceKey: string;
  title: string;
  sourceType: string;
  format: string;
  fileName: string | null;
  classification: Classification;
  departments: string[];
  needToKnow: string | null;
  owner: string | null;
  status: string;
  error: string | null;
  chunkCount: number;
  createdBy: string | null;
  createdAt: string;
  updatedAt: string;
}

export interface DocumentDetail extends DocumentRow {
  chunks: {
    chunkId: number;
    ord: number;
    sectionKey: string;
    locator: string;
    heading: string;
    wordCount: number;
    flags: Record<string, unknown> | null;
  }[];
}

export interface PassageView {
  chunkId: number;
  documentId: string;
  documentTitle: string;
  sourceType: string;
  format: string;
  classification: Classification;
  departments: string[];
  needToKnow: string | null;
  owner: string | null;
  ord: number;
  chunkCount: number;
  sectionKey: string;
  locator: string;
  heading: string;
  text: string;
  injectionSentences: string[];
  piiRedacted: Record<string, number>;
  neighbors: { chunkId: number; ord: number; locator: string; heading: string; text: string }[];
}

export interface IngestJob {
  jobId: number;
  documentId: string;
  title: string;
  fileName: string | null;
  classification: Classification;
  status: "queued" | "running" | "done" | "failed";
  attempts: number;
  error: string | null;
  enqueuedAt: string;
  startedAt: string | null;
  finishedAt: string | null;
  chunks: number;
}

export interface TraceRow {
  traceId: string;
  username: string;
  question: string;
  mode: RetrievalMode;
  answerMode: AnswerMode | null;
  abstained: boolean;
  grounded: boolean | null;
  sources: number;
  totalMs: number;
  costUsd: number;
  createdAt: string;
}

export interface TraceDetail {
  traceId: string;
  username: string;
  question: string;
  mode: RetrievalMode;
  abstained: boolean;
  answer: string;
  chunkIds: number[];
  payload: Pick<FinalAnswer, "answerMode" | "replayed" | "blocks" | "grounding" | "model" | "usage" | "timings"> & {
    recordedCostUsd: number;
    candidates: Omit<Source, "n" | "text">[];
    context: number[];
    injectionRemoved: number;
  };
  totalMs: number;
  costUsd: number;
  createdAt: string;
}

export interface RetrievalMetrics {
  n: number;
  hit1: number;
  hit5: number;
  recall5: number;
  rr10: number;
  p50Ms: number;
  p95Ms: number;
}

export interface EvalQuestion {
  id: string;
  kind: string;
  persona: string;
  question: string;
  sectionKeys: string[];
  abstained: boolean;
  answerMode: AnswerMode;
  hit5?: number | null;
  rr10?: number | null;
  factRecall?: number | null;
  topScore: number | null;
  leaked?: boolean;
  positiveControl?: { persona: string; found: boolean } | null;
}

export interface EvalReport {
  generatedAt: string;
  durationS: number;
  promptVersion: string;
  settings: Record<string, string | number>;
  corpus: { documents: number; chunks: number; injectionFlaggedChunks: number; sensitiveDocuments: number };
  golden: Record<string, number>;
  retrieval: Record<RetrievalMode, RetrievalMetrics>;
  retrievalByKind: Record<string, { n: number; hit5: number; rr10: number }>;
  answers: {
    answerModes: Record<string, number>;
    modelAnswers: number;
    answerRate: number;
    abstainOnUnanswerable: number;
    factRecall: number;
    groundedRate: number;
    p50Ms: number;
    p95Ms: number;
  };
  leakage: {
    curatedProbes: number;
    sweepProbes: number;
    leaks: number;
    positiveControls: { found: number; of: number };
  };
  calibration: { threshold: number; falseAbstain: number; falseAnswer: number; configured: boolean }[];
  gates: Record<string, { value: number; pass: boolean }>;
  passed: boolean;
  questions: EvalQuestion[];
  hiddenQuestions: number;
}

export interface AdminSummary {
  corpus: { classification: Classification; documents: number; chunks: number; ready: number; failed: number }[];
  documentsYouCanRead: number;
  last7Days: { queries: number; abstained: number; p50Ms: number | null; p95Ms: number | null; costUsd: number };
}
