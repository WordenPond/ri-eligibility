import type { AnswerWith, ProofAction, RECORD_REQUESTS } from '../lib/snapAnswers';

/** The one form that is open: an answer to record, or proof about a record. */
export type Task =
  | {
      to: AnswerWith;
      facts: string[];
      /** The answer that this is meant to take back. */
      takeBack?: string;
    }
  | { action: ProofAction; recordId: string }
  /** An income, a bill or a resource that stopped (#182). */
  | { end: (typeof RECORD_REQUESTS)[number]; recordId: string }
  /** Someone who joined the household (#182). */
  | { join: true };
