# Medicaid for elders and adults with disabilities: the SSI method

Phase 5, #38. Code: `api/app/rules/programs/abd/`. Cases: `api/golden/abd/`. Figures:
`api/params/abd/`.

Medicaid for elders and adults with disabilities (EAD), medically needy and long-term services
use the financial method of SSI (42 CFR 435.601; 210-RICR-40-00-3 section 3.2), not MAGI. Rhode
Island isn't a 209(b) State, so its method may be less restrictive than SSI's but never more
(42 CFR 435.601(b), (d)).

## Countable income (#38)

`abd.countable_income` counts one month's income of an applicant, or of a couple who both apply.
It establishes figures and decides nothing: a coverage group's rule compares them with its limit.

**Kinds of income.** `abd.income.treatment` says how each kind of income is treated:

| Treatment | Kinds | Source |
|---|---|---|
| Earned | wages, tips, net self-employment, foreign earnings | 20 CFR 416.1110 |
| Unearned, general exclusion applies | Social Security, pensions, unemployment, support, alimony, net rent, gifts | 416.1121 |
| Based on need, no general exclusion | SSI, RI Works | 416.1124(c)(12); RICR §3.4.4(A)(15) |
| Counted only in the month received | lump sums | 416.1123(a) |
| Not counted | interest, dividends, capital gains, scholarships for school, protected tribal income | 416.1103(c), 416.1124(c)(3), (22) |
| The item has to say whether it is based on need | VA benefits, other untaxed income | 416.1124(c)(12) |
| Can't be valued yet | in-kind support and maintenance | #199 |

**Exclusions, in order** (`abd.income.exclusions`, `abd.income.earned_share_excluded`):

1. Income received infrequently or irregularly, if that quarter's total is at most $30 earned or
   $60 unearned. Over that, all of it counts. The State's text says "less than"; the federal "the
   first $30" decides, because the State may not be more restrictive.
2. The $20 general exclusion, from unearned income other than income based on need, and what is
   left of it from earned income.
3. $65 of earned income, then one half of the rest. Countable earned income is rounded to the
   cent, half up.

A couple who both apply get each exclusion once, on their combined income (RICR §3.4.2(A)(2)(b),
§3.4.3(A)(1)). Unused earned income exclusions never reduce unearned income, and nothing goes
below zero.

**What waits for more facts** (#199): in-kind support and maintenance, deeming from an
ineligible spouse or parent, work expenses, a plan to achieve self-support, the student earned
income exclusion, and the one-third of child support that a child keeps. Until then the rule
asks for the value of in-kind support rather than guess it.

**Values.** `countable_unearned`, `countable_earned`, `countable_income`, `income_explained` (each
item and what happened to it), or `facts_needed` with the outcome unknown.

## Still to come

The resource test, with Rhode Island's limits and exclusions (rest of #38; the limit itself is
#53), then the coverage groups that use these figures.
