import { dateLabel } from './finance';

export type TaxScope = 'worldwide' | 'source';
export type IncomeType = 'employment' | 'interest' | 'dividends' | 'rental' | 'other';
export type TaxSection = 'income' | 'gains' | 'uncategorized';

export interface TaxPlace { id: string; country: string; currency: string; scope: TaxScope; yearStart: string; }
export interface TaxRule { placeId: string; subject: 'account' | 'category'; subjectId: string; included: boolean; }
/** `chosen` is the owner's pick for a category. `automatic` is what Daymark picks from the category's name. */
export interface CategoryIncomeType { categoryId: string; chosen: IncomeType | null; automatic: IncomeType; }
export interface TaxPlaces { places: TaxPlace[]; rules: TaxRule[]; currencies: string[]; incomeTypes: CategoryIncomeType[]; }

export interface GainTotals { gains: number; losses: number; net: number; trades: number; estimated: boolean; }
/** Results by how long the shares were held, where the country taxes a long-held sale differently. */
export interface GainTerms {
  long: number; short: number;
  /** Sales with no purchase on record, which the estimate counts both ways. */
  unknownGains: number; unknownLosses: number; unknownTrades: number;
  moreThanYears: number;
}
export type GainTerm = 'long' | 'short' | 'mixed' | 'unknown';
export interface IncomeCategory { id: string; name: string; total: number; count: number; }
export interface PlaceSummary extends TaxPlace {
  start: string;
  end: string;
  income: {total: number; leftOut: number; types: {type: IncomeType; total: number; categories: IncomeCategory[]}[]};
  gains: GainTotals & {accounts: (GainTotals & {id: string; name: string})[]; terms: GainTerms | null};
  gaps: {
    unassignedAccounts: {id: string; name: string}[];
    uncategorized: {count: number; total: number};
    missingRates: number;
    unreportedSales: number;
    tradesThrough: {id: string; name: string; through: string}[];
  };
  estimate: TaxEstimate | NoEstimate;
}
/** A question a country's rates ask. One with no `options` is an amount in minor units. */
export interface EstimateInput {
  id: string; label: string; help: string | null; options: {value: string; label: string}[] | null;
  value: string | number; answered: boolean;
  /** False for an amount that no way of taxing open to this owner depends on. */
  used: boolean;
}
/** One way the income could be taxed, with the steps that add up to its total. */
export interface EstimateScenario { id: string; label: string; total: number; lines: {label: string; base: number; tax: number}[]; }
export interface TaxEstimate {
  available: true; title: string; ratesYear: number;
  /** "choice": the owner picks a way, so the lowest counts. "range": Daymark cannot tell which applies. */
  compare: 'choice' | 'range';
  inputs: EstimateInput[]; scenarios: EstimateScenario[]; best: string;
  covered: {kinds: (IncomeType | 'gains')[]; total: number};
  notes: string[]; sources: {label: string; url: string}[];
}
/** Why there is no estimate: no rates for the country, none this early, or rates in another currency. */
export interface NoEstimate { available: false; reason: 'country' | 'year' | 'currency'; firstYear?: number; currency?: string; }
export interface TaxSummary { year: number; firstYear: number | null; places: PlaceSummary[]; }

export interface TaxItem {
  /** A transaction id for income and deposits, a broker execution id for trades. */
  id: string; date: string; label: string; detail?: string; account: string; original: number; currency: string;
  amount: number | null; included: boolean; decidedBy: 'transaction' | 'category' | 'account' | 'scope';
  estimated: boolean; rule?: boolean | null;
  /** For a sale: the first and last day its shares were bought, and whether the broker or Daymark matched them. */
  acquired?: [string, string] | null; matchedBy?: 'broker' | 'fifo' | null; term?: GainTerm;
  /** The long- and short-term parts of the amount, when the place taxes them apart and the split is known. */
  longTerm?: number; shortTerm?: number;
}
export interface TaxItems { currency: string; truncated: boolean; items: TaxItem[]; }

export const incomeLabels: Record<IncomeType, string> = {
  employment: 'Employment', interest: 'Interest', dividends: 'Dividends', rental: 'Rental', other: 'Other income',
};
export const estimateLabels: Record<IncomeType | 'gains', string> = {
  employment: 'employment income', interest: 'interest', dividends: 'dividends', rental: 'rental income',
  other: 'other income', gains: 'net realized gains',
};
export const scopeLabels: Record<TaxScope, string> = {
  worldwide: 'Everything you own and earn', source: 'Only accounts held in this country',
};

const regionCodes = ('AD AE AF AG AI AL AM AO AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BW BY BZ ' +
  'CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR ' +
  'GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GT GU GW GY HK HN HR HT HU ID IE IL IM IN IQ IR IS IT JE JM JO JP ' +
  'KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT ' +
  'MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW ' +
  'SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TG TH TJ TK TL TM TN TO TR TT TV TW TZ ' +
  'UA UG US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW').split(' ');
const regionNames = new Intl.DisplayNames('en', {type: 'region'});

export function countryName(code: string): string {
  try { return regionNames.of(code) ?? code; } catch { return code; }
}

export const countries = regionCodes.map(code => ({code, name: countryName(code)}))
  .sort((a, b) => a.name.localeCompare(b.name));

const euro = 'AT BE CY DE EE ES FI FR GR HR IE IT LT LU LV MT NL PT SI SK'.split(' ');
const currencies: Record<string, string> = {
  US: 'USD', GB: 'GBP', CH: 'CHF', CA: 'CAD', AU: 'AUD', NZ: 'NZD', JP: 'JPY', BR: 'BRL', MX: 'MXN', IN: 'INR', ZA: 'ZAR',
  SE: 'SEK', NO: 'NOK', DK: 'DKK', PL: 'PLN', CZ: 'CZK', HU: 'HUF', RO: 'RON', HK: 'HKD', SG: 'SGD', CN: 'CNY', KR: 'KRW',
  IL: 'ILS', TR: 'TRY', IS: 'ISK', TH: 'THB', MY: 'MYR', ID: 'IDR', PH: 'PHP',
};
// Countries whose personal tax year does not follow the calendar year. The owner can change the day.
const yearStarts: Record<string, string> = {GB: '04-06', AU: '07-01', NZ: '04-01', IN: '04-01', ZA: '03-01', HK: '04-01'};

/** Starting values for a new tax place. `null` leaves the currency for the owner to pick. */
export function placeDefaults(country: string): {currency: string | null; yearStart: string} {
  return {currency: euro.includes(country) ? 'EUR' : currencies[country] ?? null, yearStart: yearStarts[country] ?? '01-01'};
}

const monthDay = new Intl.DateTimeFormat('en-US', {month: 'short', day: 'numeric', timeZone: 'UTC'});

export function yearStartLabel(value: string): string {
  return monthDay.format(new Date(`2001-${value}T00:00:00Z`));
}

/** "2026" for a calendar tax year, "2026–27" for one that runs into the next year. */
export function taxYearLabel(year: number, yearStart: string): string {
  return yearStart === '01-01' ? String(year) : `${year}–${String(year + 1).slice(-2)}`;
}

/** The tax year in progress today, named by the year it starts in. */
export function currentTaxYear(yearStart: string, today = new Date()): number {
  const [month, day] = yearStart.split('-').map(Number);
  const started = today.getMonth() + 1 > month || (today.getMonth() + 1 === month && today.getDate() >= day);
  return today.getFullYear() - (started ? 0 : 1);
}

export function periodLabel(place: {start: string; end: string}): string {
  return dateLabel(place.start, true) + ' – ' + dateLabel(place.end, true);
}

const samplePlaces: TaxPlace[] = [
  {id: 'sample-us', country: 'US', currency: 'USD', scope: 'worldwide', yearStart: '01-01'},
  {id: 'sample-pt', country: 'PT', currency: 'EUR', scope: 'source', yearStart: '01-01'},
];

export const sampleTaxPlaces: TaxPlaces = {places: samplePlaces, rules: [], currencies: ['EUR', 'USD'], incomeTypes: []};

export function sampleTaxSummary(year: number): TaxSummary {
  const period = {start: `${year}-01-01`, end: `${year}-12-31`};
  const broker = {id: 'sample-broker', name: 'Brokerage'};
  return {year, firstYear: 2025, places: [
    {...samplePlaces[0], ...period,
      income: {total: 8642300, leftOut: 0, types: [
        {type: 'employment', total: 7920000, categories: [{id: 'paychecks', name: 'Paychecks', total: 7920000, count: 24}]},
        {type: 'interest', total: 48200, categories: [{id: 'interest', name: 'Interest', total: 48200, count: 12}]},
        {type: 'dividends', total: 61300, categories: [{id: 'dividends', name: 'Dividends & Capital Gains', total: 61300, count: 4}]},
        {type: 'rental', total: 612800, categories: [{id: 'rental', name: 'Rental income', total: 612800, count: 12}]},
      ]},
      gains: {gains: 412600, losses: -138400, net: 274200, trades: 9, estimated: false,
        accounts: [{...broker, gains: 412600, losses: -138400, net: 274200, trades: 9, estimated: false}],
        terms: {long: 200000, short: 74200, unknownGains: 0, unknownLosses: 0, unknownTrades: 0, moreThanYears: 1}},
      gaps: {unassignedAccounts: [], uncategorized: {count: 3, total: 41500}, missingRates: 0, unreportedSales: 0,
        tradesThrough: []},
      estimate: {available: true, title: 'Federal income tax', ratesYear: year, compare: 'range', best: 'low',
        inputs: [
          {id: 'status', label: 'Filing status', help: null, value: 'single', answered: true, used: true,
            options: [{value: 'single', label: 'Single'}, {value: 'joint', label: 'Married filing jointly'}]},
          {id: 'other_income', label: 'Other income before tax', help: null, options: null, value: 7920000, answered: true, used: true},
        ],
        scenarios: [
          {id: 'low', label: 'If dividends are qualified', total: 200939, lines: [
            {label: 'Interest, rental income and short-term gains at ordinary rates', base: 735200, tax: 161744},
            {label: 'Dividends and long-term gains at long-term rates', base: 261300, tax: 39195}]},
          {id: 'high', label: 'If dividends are ordinary', total: 205230, lines: [
            {label: 'Interest, rental income, dividends and short-term gains at ordinary rates', base: 796500, tax: 175230},
            {label: 'Long-term gains at long-term rates', base: 200000, tax: 30000}]},
        ],
        covered: {kinds: ['interest', 'dividends', 'rental', 'gains'], total: 996500},
        notes: ['Daymark does not know which dividends are qualified, so it shows both ends.',
          'A sale is long-term when what was sold was held for more than one year.',
          'Worked out as for a US resident who takes the standard deduction. Itemized deductions, credits, state and local tax, and tax paid to other countries are not applied.'],
        sources: [{label: 'IRS Rev. Proc. 2025-32', url: 'https://www.irs.gov/pub/irs-drop/rp-25-32.pdf'}]}},
    {...samplePlaces[1], ...period,
      income: {total: 571900, leftOut: 40, types: [
        {type: 'interest', total: 11900, categories: [{id: 'interest', name: 'Interest', total: 11900, count: 4}]},
        {type: 'rental', total: 560000, categories: [{id: 'rental', name: 'Rental income', total: 560000, count: 12}]},
      ]},
      gains: {gains: 0, losses: 0, net: 0, trades: 0, estimated: false, accounts: [], terms: null},
      gaps: {unassignedAccounts: [broker], uncategorized: {count: 0, total: 0}, missingRates: 0, unreportedSales: 0,
        tradesThrough: []},
      estimate: {available: true, title: 'IRS', ratesYear: year, compare: 'choice', best: 'flat',
        inputs: [{id: 'residence', label: 'Tax residence', help: null, value: 'nonresident', answered: false, used: true,
          options: [{value: 'resident', label: 'Resident in Portugal'}, {value: 'nonresident', label: 'Not resident in Portugal'}]}],
        scenarios: [{id: 'flat', label: 'Flat rates (taxas especiais)', total: 143332, lines: [
          {label: 'Interest, dividends and gains at 28%', base: 11900, tax: 3332},
          {label: 'Rental income at 25%', base: 560000, tax: 140000}]}],
        covered: {kinds: ['interest', 'dividends', 'rental', 'gains'], total: 571900},
        notes: ['Non-residents are taxed at the flat rates. Residents of the EU or EEA can ask for the general rates instead.'],
        sources: [{label: 'Código do IRS, artigo 72.º', url: 'https://info.portaldasfinancas.gov.pt/pt/informacao_fiscal/codigos_tributarios/cirs_rep/Pages/irs72.aspx'}]}},
  ]};
}
