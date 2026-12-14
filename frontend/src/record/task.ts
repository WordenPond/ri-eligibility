import type { AnswerWith, ProofAction } from '../lib/snapAnswers';

/** The one form that is open: an answer to record, or proof about a record. */
export type Task =
  | {
      to: AnswerWith;
      facts: string[];
      /** The answer that this is meant to take back. */
      takeBack?: string;
    }
  | { action: ProofAction; recordId: string };
