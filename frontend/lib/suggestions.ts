/** Questions to try, per persona. Each is in the golden set; some fall outside the persona's access. */
export const SUGGESTIONS: Record<string, string[]> = {
  contractor: [
    "Is multi-factor authentication required for privileged accounts?",
    "What information must audit records contain?",
    "How many failed sign-in attempts lock a Corvane account?",
  ],
  engineer: [
    "How many failed sign-in attempts lock a Corvane account?",
    "What should a new engineer do in their first week?",
    "What was the critical finding in the 2026 external penetration test?",
  ],
  hr: [
    "What is the 2027 merit increase budget?",
    "What is the 2027 salary range for a Senior Software Engineer?",
    "What is Quillmont Analytics' workshare in the teaming agreement?",
  ],
  contracts: [
    "What is the price to win on the Nightjar proposal?",
    "Which clause is required when a contract may require access to classified information?",
    "What is the Project Halyard deal price?",
  ],
  ciso: [
    "What caused incident IR-2026-014?",
    "How many findings did the 2026 external penetration test report?",
    "Which company is Corvane planning to acquire?",
  ],
  cfo: [
    "What price do we recommend paying for Tessaline Geospatial?",
    "What is the FY2027 revenue forecast?",
    "What is the price to win on the Nightjar proposal?",
  ],
  admin: [
    "Can I paste confidential text into an external AI tool?",
    "How often is the access list of a RESTRICTED document reviewed?",
    "What did the 2026 penetration test find?",
  ],
};

/** Compare presets: one question, personas that should get different results. */
export const COMPARE_PRESETS = [
  { question: "What caused incident IR-2026-014?", personas: ["engineer", "cfo", "ciso"] },
  { question: "What is the price to win on the Nightjar proposal?", personas: ["engineer", "cfo", "contracts"] },
  { question: "How many failed sign-in attempts lock a Corvane account?", personas: ["contractor", "engineer"] },
  { question: "What is the 2027 merit increase budget?", personas: ["contractor", "engineer", "hr"] },
];
