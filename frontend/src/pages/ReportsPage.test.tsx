/** The reports for supervisors (ADR 0012, #332, #333). Made-up totals only. */
import { act, cleanup, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import i18n from '../i18n';
import en from '../i18n/locales/en.json';
import {
  lastDays,
  monthsOver,
  type Asked,
  quartersOver,
  type Caseload,
  type Compliance,
  type Form,
  type Measure,
  type ProgramCaseload,
} from '../lib/reports';
import { renderApp, respond, stubApi, WORKER } from '../test/intake';
import { axeViolations } from '../test/render';
import { silentConsole } from '../test/silentConsole';

silentConsole();

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'], now: new Date('2026-12-24T17:00:00Z') });
});
afterEach(async () => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  await i18n.changeLanguage('en');
});

const about = {
  since: '2026-11-25',
  until: '2026-12-24',
  as_of: '2026-12-24T17:00:00Z',
  demo: false,
  demo_decisions_left_out: 0,
  disclaimer: 'x',
  counted_at: '2026-12-24T17:03:00Z',
  preparing: false,
};

/** What the API answers while the worker counts a report (#399). */
const ASKED: Asked = {
  id: '00000000-0000-4000-8000-000000000001',
  report: 'fns_366b',
  since: '2026-07-01',
  until: '2026-09-30',
  as_of: '2026-12-24T17:00:00Z',
  asked_at: '2026-12-24T17:00:00Z',
  state: 'preparing',
  refused: null,
  run: null,
};

const SNAP: ProgramCaseload = {
  program: 'snap',
  unit: 'household',
  applications_filed: 1204,
  applications_waiting: 31,
  decided: 80,
  approved: 60,
  denied: 20,
  denied_procedural: 5,
  approval_rate: 0.75,
  days_to_decide_median: 12.5,
  days_to_decide_longest: 44,
  notices_given: 79,
  days_to_notice_median: 1,
  renewals: {
    due: 0,
    renewed_in_time: 0,
    ended_in_time: 0,
    decided_late: 0,
    not_decided: 0,
    in_time_rate: null,
  },
};
const CASELOAD: Caseload = {
  ...about,
  report: 'caseload',
  programs: [SNAP, { ...SNAP, program: 'magi', unit: 'individual', applications_filed: 7 }],
};

const measure = (more: Partial<Measure>): Measure => ({
  ...{ measure: 'medicaid_application', title: 'x', program: 'magi', source: '42 CFR 435.912' },
  ...{ parameters: [], due: 10, in_time: 6, excused: 2, late: 1, not_done: 1 },
  ...{ in_time_rate: 0.75, longest_late_days: 9, not_complete: null, asked_late: null },
  ...{ blank: null, note: 'until_told' },
  ...more,
});
const nothing = { due: null, in_time: null, excused: null, late: null, not_done: null };
const COMPLIANCE: Compliance = {
  ...about,
  report: 'compliance',
  demo: true,
  demo_decisions_left_out: 2,
  measures: [
    measure({}),
    measure({
      ...nothing,
      ...{ program: 'ead', in_time_rate: null, longest_late_days: null, blank: 'limit_not_known' },
    }),
    measure({ measure: 'medicaid_complete_application', not_complete: 4, asked_late: 3 }),
    measure({
      ...{ measure: 'snap_missed_interview_notice', program: 'snap', due: 5, not_done: 2 },
      ...{ in_time: null, late: null, excused: 0, in_time_rate: null, longest_late_days: null },
      note: 'no_number_of_days',
    }),
    measure({
      measure: 'brand_new',
      title: 'Something new',
      note: 'new_note',
      longest_late_days: null,
      late: 0,
    }),
  ],
  explanations: {
    until_told: 'x',
    limit_not_known: 'x',
    no_number_of_days: 'x',
    new_note: 'A new note',
  },
};

const FORM: Form = {
  ...about,
  report: 'fns-366b',
  since: '2026-07-01',
  until: '2026-09-30',
  edition: 'FNS-366B (10/22)',
  source: 'https://example.org/form',
  version: 1,
  figures: [
    { line: '3(a)', title: 'Initial applications: approvals', value: 0, blank: null, note: null },
    { line: '3(d)', title: 'Overdue', value: null, blank: 'no_standard', note: null },
    { line: '7(b)', title: 'Hearings held', value: 3, blank: null, note: 'held' },
    { line: '11b', title: 'Type', value: 'A', blank: null, note: null },
  ],
  explanations: { no_standard: 'No limit on record.', held: 'On the merits.' },
};

const DAYS = 'since=2026-11-25&until=2026-12-24';
const SUPERVISOR = ['profile:read', 'report:run'];

function open(
  path: string,
  get: Record<string, () => Promise<unknown>> = {},
  permissions = SUPERVISOR,
  post: (url: string) => Promise<unknown> = () => respond(202, ASKED),
) {
  const stubbed = stubApi({
    permissions,
    get: Object.fromEntries(Object.entries(get).map(([k, v]) => [`/v1/reports/${k}`, v])),
    post,
  });
  return { ...stubbed, ...renderApp(path) };
}
const cells = (row: HTMLElement) =>
  within(row)
    .getAllByRole('cell')
    .map((c) => c.textContent);
const row = (name: string) => screen.getByRole('rowheader', { name }).closest('tr') as HTMLElement;

describe('the list of reports', () => {
  it('is in the menu of those who may see it, and leads to each report', async () => {
    const { container } = open('/');
    await userEvent.click(await screen.findByRole('link', { name: 'Reports' }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Reports' })).toBeInTheDocument();
    const links = within(screen.getByRole('main')).getAllByRole('link');
    expect(links.map((l) => l.getAttribute('href'))).toEqual([
      '/reports/caseload',
      '/reports/compliance',
      '/reports/fns-366b',
      '/reports/performance-indicators',
      '/reports/eligibility-processing',
    ]);
    expect(await axeViolations(container)).toEqual([]);
  });

  it('is not for a worker, who is asked nothing of the API', async () => {
    const { reads } = open('/reports/caseload', {}, WORKER);
    expect(await screen.findByText(/Your account may not see the reports/)).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Reports' })).toBeNull();
    expect(reads()).toEqual([]);
  });

  it('says so when there is no such report', async () => {
    const { reads } = open('/reports/payments');
    expect(await screen.findByText(/There is no report with this name/)).toBeInTheDocument();
    expect(reads()).toEqual([]);
  });
});

describe('the caseload', () => {
  it('counts the last 30 days by program, and says what there is nothing to measure of', async () => {
    const { container } = open('/reports/caseload', {
      [`caseload?${DAYS}`]: () => respond(200, CASELOAD),
    });
    expect(
      await screen.findByText('From November 25, 2026 through December 24, 2026.'),
    ).toBeInTheDocument();
    expect(cells(row('Applications filed'))).toEqual(['1,204', '7']);
    expect(cells(row('Share approved'))).toEqual(['75%', '75%']);
    expect(cells(row('Days to decide (median)'))[0]).toBe('12.5');
    expect(cells(row('Renewals due'))[0]).toBe('0');
    expect(cells(row('Share of renewals decided in time'))[0]).toBe('None to measure');
    expect(screen.getByText(/do not share these figures outside the agency/)).toBeInTheDocument();
    expect(screen.queryByText(/DEMO MODE/)).toBeNull();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('keeps the days on the page when they are refused, to choose others', async () => {
    const { reads } = open('/reports/caseload?since=2026-01-01&until=2026-12-24', {
      'caseload?since=2026-01-01&until=2026-12-24': () =>
        respond(422, { detail: 'period_too_long' }),
      [`caseload?${DAYS}`]: () => respond(200, CASELOAD),
    });
    expect(await screen.findByRole('alert')).toHaveTextContent('Choose at most 92 days');
    const first = screen.getByLabelText('First day');
    expect(first).toHaveValue('2026-01-01');
    await userEvent.clear(first);
    await userEvent.type(first, '2026-11-25');
    await userEvent.click(screen.getByRole('button', { name: 'Show these days' }));
    await screen.findByText('Applications filed');
    expect(reads().at(-1)).toBe(`/api/v1/reports/caseload?${DAYS}`);
  });
});

describe('how the time limits were kept', () => {
  it('shows each limit by program, and never a zero for what is not measured', async () => {
    const { container } = open('/reports/compliance', {
      [`compliance?${DAYS}`]: () => respond(200, COMPLIANCE),
    });
    const title = 'Applicants told of the decision within 45 or 90 days';
    const heading = await screen.findByRole('heading', { level: 2, name: title });
    const limit = within(heading.parentElement as HTMLElement);
    const [magi, ead] = limit.getAllByRole('row').slice(1) as [HTMLElement, HTMLElement];
    expect(cells(magi)).toEqual(['10', '6', '2', '1', '1', '75%', '9']);
    expect(cells(ead)).toEqual(Array(7).fill('Not measured'));
    expect(limit.getByText(/^Each person applying, until their notice/)).toBeInTheDocument();
    expect(limit.getByText(/^Not measured: the limit/)).toBeInTheDocument();
    expect(limit.queryByText('Still waiting for something asked for')).toBeNull();
    expect(screen.getByText(/so this report cannot be submitted/)).toBeInTheDocument();
    expect(screen.getByText(/^2 decisions made in DEMO MODE/)).toBeInTheDocument();
    expect(await axeViolations(container)).toEqual([]);
  });

  it('adds what still waits only for the limit that runs from a complete application', async () => {
    open('/reports/compliance', { [`compliance?${DAYS}`]: () => respond(200, COMPLIANCE) });
    const heading = await screen.findByRole('heading', { name: /30 or 90 days of a complete/ });
    const limit = within(heading.parentElement as HTMLElement);
    expect(limit.getByText('Still waiting for something asked for')).toBeInTheDocument();
    expect(cells(limit.getAllByRole('row')[1] as HTMLElement)).toEqual([
      '10',
      '6',
      '2',
      '1',
      '1',
      '4',
      '3',
      '75%',
      '9',
    ]);
  });

  it('has nothing in time or late where the law sets no number of days', async () => {
    open('/reports/compliance', { [`compliance?${DAYS}`]: () => respond(200, COMPLIANCE) });
    const heading = await screen.findByRole('heading', { name: /missed interview given/ });
    const limit = within(heading.parentElement as HTMLElement);
    expect(cells(limit.getAllByRole('row')[1] as HTMLElement)).toEqual([
      ...['5', 'Not measured', '0', 'Not measured', '2', 'Not measured', 'Not measured'],
    ]);
  });

  it('shows a measure without words of ours in the English of the API', async () => {
    open('/reports/compliance', { [`compliance?${DAYS}`]: () => respond(200, COMPLIANCE) });
    expect(await screen.findByText('Something new')).toHaveAttribute('lang', 'en');
    expect(screen.getByText('A new note')).toHaveAttribute('lang', 'en');
    expect(screen.getByText('None late')).toBeInTheDocument();
  });

  it('has words for every measure and explanation there is', () => {
    const { measures, explanations } = en.reports.compliance;
    expect(Object.keys(measures)).toHaveLength(13);
    expect(Object.keys(explanations)).toHaveLength(12);
  });
});

describe('a federal form', () => {
  it('shows the latest quarter that is over, line by line, with why a line is blank', async () => {
    const { container } = open('/reports/fns-366b', {
      'fns-366b?fiscal_year=2026&quarter=4': () => respond(200, FORM),
    });
    await screen.findByText('Initial applications: approvals');
    expect(cells(row('3(a)'))[1]).toBe('0');
    expect(cells(row('3(d)'))[1]).toBe('Not measured');
    expect(row('3(d)')).toHaveTextContent('No limit on record.');
    expect(cells(row('7(b)'))[1]).toBe('3');
    expect(row('7(b)')).toHaveTextContent('On the merits.');
    expect(cells(row('11b'))[1]).toBe('A');
    expect(screen.getByText('Hearings held')).toHaveAttribute('lang', 'en');
    expect(screen.getByLabelText('Quarter')).toHaveDisplayValue('Fiscal year 2026, quarter 4');
    expect(await axeViolations(container)).toEqual([]);
  });

  it('asks for the month chosen', async () => {
    const { reads } = open('/reports/performance-indicators', {
      'performance-indicators?year=2026&month=11': () => respond(200, FORM),
      'performance-indicators?year=2026&month=3': () => respond(200, FORM),
    });
    await screen.findByText('Hearings held');
    await userEvent.selectOptions(screen.getByLabelText('Month'), 'March 2026');
    await userEvent.click(screen.getByRole('button', { name: 'Show' }));
    await screen.findByText('Hearings held');
    expect(reads()).toEqual([
      '/api/v1/reports/performance-indicators?year=2026&month=11',
      '/api/v1/reports/performance-indicators?year=2026&month=3',
    ]);
  });

  it('shows the latest month for one in the address that is not over', async () => {
    open('/reports/eligibility-processing?period=2027-05', {
      'eligibility-processing?year=2026&month=11': () => respond(200, FORM),
    });
    await screen.findByText('Hearings held');
    expect(screen.getByLabelText('Month')).toHaveValue('2026-11');
  });

  it('says so when it could not be made', async () => {
    open('/reports/fns-366b', {
      'fns-366b?fiscal_year=2026&quarter=4': () => respond(500, {}),
    });
    expect(await screen.findByRole('alert')).toHaveTextContent('The report could not be made.');
  });

  it('is in Spanish around the English of the form', async () => {
    open('/reports/fns-366b', { 'fns-366b?fiscal_year=2026&quarter=4': () => respond(200, FORM) });
    await screen.findByText('Hearings held');
    await act(() => i18n.changeLanguage('es'));
    expect(await screen.findByText(/Las líneas y sus notas están en inglés/)).toBeInTheDocument();
    expect(cells(row('3(d)'))[1]).toBe('No se mide');
    expect(screen.getByLabelText('Trimestre')).toHaveDisplayValue('Año fiscal 2026, trimestre 4');
  });
});

describe('counted by the worker, and kept (#399)', () => {
  const QUARTER = 'fns-366b?fiscal_year=2026&quarter=4';

  it('says when it was counted, and counts it again when asked', async () => {
    let counted = false;
    const { posts } = open(
      '/reports/fns-366b',
      { [QUARTER]: () => respond(200, { ...FORM, preparing: counted }) },
      SUPERVISOR,
      () => {
        counted = true;
        return respond(202, ASKED);
      },
    );
    expect(await screen.findByText(/^Counted on December 24, 2026.*12:03/)).toBeInTheDocument();
    expect(screen.queryByText(/A newer count is being prepared/)).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Count again, as of now' }));
    expect(await screen.findByRole('status')).toHaveTextContent('A newer count is being prepared');
    // The one counted before stays on the page meanwhile, and it can't be asked for twice.
    expect(screen.getByText('Hearings held')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Count again, as of now' })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
    expect(posts().map((p) => p.url)).toEqual([`/api/v1/reports/${QUARTER}`]);
  });

  it('asks for a report nobody has counted, and shows it once it is ready', async () => {
    let state: 'none' | 'asked' | 'counted' = 'none';
    vi.useFakeTimers({
      toFake: ['Date', 'setTimeout', 'setInterval'],
      now: new Date('2026-12-24T17:00:00Z'),
      shouldAdvanceTime: true,
    });
    const { container } = open(
      '/reports/fns-366b',
      {
        [QUARTER]: () =>
          ({
            none: () => respond(404, { detail: 'not_counted' }),
            asked: () => respond(202, ASKED),
            counted: () => respond(200, FORM),
          })[state](),
      },
      SUPERVISOR,
      () => {
        state = 'asked';
        return respond(202, ASKED);
      },
    );
    expect(await screen.findByRole('alert')).toHaveTextContent(
      "This report hasn't been counted for this period yet.",
    );
    await userEvent.click(screen.getByRole('button', { name: 'Count this report' }));
    expect(await screen.findByRole('status')).toHaveTextContent('This report is being counted.');
    expect(await axeViolations(container)).toEqual([]);
    state = 'counted';
    await act(() => vi.advanceTimersByTimeAsync(5000));
    expect(await screen.findByText('Hearings held')).toBeInTheDocument();
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('says so when it could not be asked for', async () => {
    open(
      '/reports/fns-366b',
      { [QUARTER]: () => respond(404, { detail: 'not_counted' }) },
      SUPERVISOR,
      () => respond(500, {}),
    );
    await userEvent.click(await screen.findByRole('button', { name: 'Count this report' }));
    expect(
      await screen.findByText("The report couldn't be asked for. Try again."),
    ).toBeInTheDocument();
  });
});

describe('the periods', () => {
  it.each([
    ['2026-12-31', '2026-4', '2026-11'],
    ['2027-01-01', '2027-1', '2026-12'],
    ['2026-10-01', '2026-4', '2026-09'],
    ['2026-09-30', '2026-3', '2026-08'],
    ['2026-04-01', '2026-2', '2026-03'],
  ])('on %s the latest quarter over is %s and the latest month %s', (today, quarter, month) => {
    expect(quartersOver(today)[0]).toBe(quarter);
    expect(monthsOver(today)[0]).toBe(month);
  });

  it('go back in order, over a new year', () => {
    expect(quartersOver('2027-01-01', 3)).toEqual(['2027-1', '2026-4', '2026-3']);
    expect(monthsOver('2027-02-10', 3)).toEqual(['2027-01', '2026-12', '2026-11']);
    expect(lastDays('2026-12-24')).toEqual({ since: '2026-11-25', until: '2026-12-24' });
  });
});
