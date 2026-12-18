/**
 * What a decision page has no words for, of the tokens the API harvests from the rules it shows
 * (`make snap-words`: `snapRuleTokens.json`, `ssiRuleTokens.json`). The page looks each up under
 * `explain` in the locale files; a missing one is a silent fallback to the API's English (#135, #254).
 */
export interface RuleTokens {
  steps: string[];
  names: string[];
  choices: string[];
  figures: string[];
  reasons: string[];
}

export function missingWords(
  tokens: RuleTokens,
  locale: { explain: unknown },
  unshown: ReadonlySet<string> = new Set(),
): string[] {
  const explain = locale.explain as Record<string, Record<string, unknown>>;
  const has = (group: string, key: string) => key in (explain[group] ?? {});
  const missing: string[] = [];
  for (const step of tokens.steps) if (!has('steps', step)) missing.push(`steps.${step}`);
  for (const figure of tokens.figures)
    if (!has('figures', figure)) missing.push(`figures.${figure}`);
  for (const reason of tokens.reasons)
    if (!has('reasons', reason)) missing.push(`reasons.${reason}`);
  // A choice's words may live under explain.choices or, for a reason code, explain.reasons.
  for (const choice of tokens.choices)
    if (!has('choices', choice) && !has('reasons', choice)) missing.push(`choices.${choice}`);
  // A value name's words may live under explain.names or explain.facts.
  for (const name of tokens.names)
    if (!has('names', name) && !has('facts', name) && !unshown.has(name))
      missing.push(`names.${name}`);
  return missing;
}
