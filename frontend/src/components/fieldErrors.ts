/** What is wrong with the fields of the form around them, by the id of the field. */
import { createContext, useContext } from 'react';

export interface FieldProblem {
  /** Null when it isn't about a field on the page. */
  id: string | null;
  text: string;
  /** The API's own (English) message. */
  detail?: string;
}

export const FieldErrors = createContext<FieldProblem[]>([]);

export const useFieldError = (id: string): FieldProblem | undefined =>
  useContext(FieldErrors).find((e) => e.id === id);
