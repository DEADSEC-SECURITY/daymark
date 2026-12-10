import { DatePipe, NgTemplateOutlet, ViewportScroller } from '@angular/common';
import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { ResearchPage, researchPages } from './company-research-routes';
import { dateLabel, formatPrice } from './finance';
import { Holding, HoldingFacts } from './holding-facts';
import { NetWorthChart } from './net-worth-chart';
import { PreviewStore } from './preview-store';
import { ResearchChart, ResearchPoint } from './research-chart';
import { WorkflowResource } from './workflow-tools';

interface Company {
  companyName: string; exchangeFullName?: string; industry?: string; country?: string; ipoDate?: string;
  website?: string; marketCapitalization?: number; shareOutstanding?: number;
}

type Coverage = 'available' | 'missing' | 'restricted' | 'temporary';
type Dataset = 'prices' | 'metrics' | 'earnings' | 'recommendations' | 'news' | 'reported' | 'targets' | 'ownership' |
  'peers' | 'dividends' | 'epsForecasts' | 'revenueForecasts' | 'executives' | 'insiders' | 'filings';
type MetricFormat = 'multiple' | 'percent' | 'price' | 'number';
type Amount = {value: number; currency: string};
type Statement = {date: string; amounts: Record<string, Amount>};
type Forecast = {date: string; numberAnalysts?: number; epsAvg?: number; epsLow?: number; epsHigh?: number; revenueAvg?: number};

interface Research {
  status: 'available' | 'unconfigured' | 'unavailable' | 'pending' | 'temporary' | 'restricted';
  profile: Company | null;
  positions: Holding[];
  updatedAt?: string;
  stale?: boolean;
  metrics?: Record<string, number>;
  coverage?: Partial<Record<Dataset, Coverage>>;
  reported?: Statement[];
  targets?: {date?: string; targetMean?: number; targetMedian?: number; targetLow?: number; targetHigh?: number;
    numberAnalysts?: number} | null;
  ownership?: {name: string; shares: number; date: string | null}[];
  prices?: {date: string; price: number; quotedAt: string}[];
  earnings?: {date: string; actual?: number; estimate?: number; surprisePercent?: number}[];
  recommendations?: {date: string; strongBuy?: number; buy?: number; hold?: number; sell?: number; strongSell?: number}[];
  news?: {url: string; headline: string; publishedAt: string; publisher: string}[];
  peers?: string[];
  peerSnapshots?: Record<string, {name?: string; pe?: number; ps?: number}>;
  dividends?: {date: string; amount: number}[];
  epsForecasts?: Forecast[];
  revenueForecasts?: Forecast[];
  executives?: {name: string; title: string; since: string; compensation: number | null; currency: string | null}[];
  insiders?: {name: string; date: string; change: number; code: string}[];
  filings?: {date: string; form: string; url: string}[];
}

const statementGroups = {
  performance: [
    ['revenue', 'Revenue'], ['costOfRevenue', 'Cost of revenue'], ['grossProfit', 'Gross profit'],
    ['researchExpense', 'Research and development'], ['sellingExpense', 'Selling, general and administrative'],
    ['operatingIncome', 'Operating income'], ['netIncome', 'Net income'],
    ['operatingCash', 'Operating cash flow'], ['capitalSpending', 'Capital expenditure'],
  ],
  health: [
    ['assets', 'Total assets'], ['currentAssets', 'Current assets'], ['cash', 'Cash and cash equivalents'],
    ['liabilities', 'Total liabilities'], ['currentLiabilities', 'Current liabilities'],
    ['currentDebt', 'Current portion of long-term debt'], ['longTermDebt', 'Long-term debt'], ['equity', 'Shareholders’ equity'],
  ],
  dividends: [['cashDividends', 'Cash dividends paid'], ['buybacks', 'Share repurchases'], ['operatingCash', 'Operating cash flow']],
};

type MetricSpec = [key: string, label: string, format: MetricFormat];
const metricGroups = {
  valuation: [
    ['peTTM', 'P/E · trailing 12 months', 'multiple'], ['psTTM', 'Price / sales', 'multiple'],
    ['pbAnnual', 'Price / book', 'multiple'], ['pfcfShareTTM', 'Price / free cash flow', 'multiple'],
    ['beta', 'Beta', 'number'],
  ],
  performance: [
    ['revenueGrowthTTMYoy', 'Revenue growth · YoY', 'percent'], ['epsGrowthTTMYoy', 'EPS growth · YoY', 'percent'],
    ['revenueGrowth5Y', 'Revenue growth · 5 years', 'percent'], ['epsGrowth5Y', 'EPS growth · 5 years', 'percent'],
    ['grossMarginTTM', 'Gross margin', 'percent'], ['operatingMarginTTM', 'Operating margin', 'percent'],
    ['netProfitMarginTTM', 'Net margin', 'percent'], ['roeTTM', 'Return on equity', 'percent'],
    ['roaTTM', 'Return on assets', 'percent'], ['roiTTM', 'Return on investment', 'percent'],
  ],
  health: [
    ['currentRatioAnnual', 'Current ratio', 'multiple'], ['quickRatioAnnual', 'Quick ratio', 'multiple'],
    ['totalDebt/totalEquityAnnual', 'Debt / equity', 'multiple'], ['longTermDebt/equityAnnual', 'Long-term debt / equity', 'multiple'],
    ['netInterestCoverageAnnual', 'Interest coverage', 'multiple'],
  ],
  dividends: [
    ['dividendYieldIndicatedAnnual', 'Indicated yield', 'percent'], ['dividendPerShareAnnual', 'Annual dividend per share', 'price'],
    ['payoutRatioTTM', 'Earnings payout ratio', 'percent'], ['dividendGrowthRate5Y', 'Dividend growth · 5 years', 'percent'],
  ],
} satisfies Record<string, MetricSpec[]>;

const legacySections: Record<string, ResearchPage> = {
  'company-financials': 'performance', 'company-earnings': 'performance', 'company-ownership': 'ownership', 'company-news': 'news',
};

const compact = new Intl.NumberFormat('en-US', {notation: 'compact', maximumFractionDigits: 2});
const decimal = new Intl.NumberFormat('en-US', {maximumFractionDigits: 2});
const ranges = [{label: '1M', days: 30}, {label: '3M', days: 90}, {label: '6M', days: 180}, {label: '1Y', days: 365}];

function ratio(numerator: Amount | undefined, denominator: Amount | undefined): number | null {
  return numerator && denominator && denominator.value > 0 && numerator.currency === denominator.currency ?
    numerator.value / denominator.value * 100 : null;
}

@Component({
  selector: 'daymark-company-research',
  imports: [DatePipe, HoldingFacts, NetWorthChart, NgTemplateOutlet, ResearchChart, RouterLink],
  templateUrl: './company-research.html',
  styleUrl: './company-research.css',
})
export default class CompanyResearch {
  readonly store = inject(PreviewStore);
  private readonly route = inject(ActivatedRoute);
  private readonly viewport = inject(ViewportScroller);
  private readonly params = toSignal(this.route.paramMap, {requireSync: true});
  private readonly query = toSignal(this.route.queryParamMap, {requireSync: true});
  private readonly fragment = toSignal(this.route.fragment);
  readonly symbol = computed(() => (this.params().get('symbol') ?? '').toUpperCase());
  readonly currency = computed(() => (this.query().get('currency') ?? 'USD').toUpperCase());
  readonly account = computed(() => this.query().get('account'));
  readonly linkParams = computed(() => ({currency: this.currency(), account: this.account()}));
  readonly pages = researchPages;
  readonly page = computed(() => {
    const selected = this.params().get('page') ?? legacySections[this.fragment() ?? ''] ?? 'overview';
    return this.pages.find(page => page.id === selected)?.id ?? null;
  });
  readonly valid = computed(() => /^[A-Z0-9][A-Z0-9.\-]{0,23}$/.test(this.symbol()) && /^[A-Z]{3}$/.test(this.currency()));
  readonly research = new WorkflowResource<Research>(this.store, () =>
    '/investments/research?' + new URLSearchParams({symbol: this.symbol(), currency: this.currency()}));
  readonly data = this.research.data;
  readonly profile = computed(() => this.data()?.profile);
  readonly positions = computed(() => this.data()?.positions ?? []);
  readonly name = computed(() => this.profile()?.companyName || this.positions()[0]?.description || this.symbol());
  readonly meta = computed(() => {
    const profile = this.profile();
    return [profile?.exchangeFullName, this.symbol(), profile?.industry, profile?.country].filter(Boolean).join(' · ');
  });
  readonly metrics = computed(() => this.data()?.metrics ?? {});
  readonly statements = computed(() => this.data()?.reported ?? []);
  readonly current = computed(() => this.data()?.prices?.at(-1));
  readonly range = signal(365);
  readonly ranges = ranges;
  readonly detailPeriod = signal('');
  readonly statementGroups = statementGroups;
  readonly scenarioPE = signal<number | null>(null);
  readonly latestReport = computed(() => this.statements()[0]);
  readonly report = computed(() => this.statements().find(row => row.date === this.detailPeriod()) ?? this.latestReport());
  readonly recommendations = computed(() => this.data()?.recommendations?.[0]);
  readonly date = dateLabel;
  readonly price = formatPrice;
  readonly compact = compact;
  readonly fullNumber = decimal;
  readonly priceAxis = (value: number) => formatPrice(value, this.currency());
  readonly amountAxis = (value: number) => compact.format(value);
  readonly percentAxis = (value: number) => this.metric(value, 'percent') ?? '';

  readonly marketCap = computed(() => {
    const value = this.profile()?.marketCapitalization;
    return value == null ? null : this.amount({value: value * 1_000_000, currency: this.currency()});
  });
  readonly history = computed(() => {
    const latest = this.current();
    if (!latest) return [];
    const cutoff = new Date(latest.date);
    cutoff.setUTCDate(cutoff.getUTCDate() - this.range());
    return (this.data()?.prices ?? []).filter(point => point.date >= cutoff.toISOString().slice(0, 10))
      .map(point => ({date: point.date, balance: Math.round(point.price * 100)}));
  });
  readonly quoteReturns = computed(() => {
    const prices = this.data()?.prices ?? [];
    const latest = prices.at(-1);
    return [{label: '1D', days: 1}, ...ranges.filter(row => row.days !== 180)].map(({label, days}) => {
      if (!latest) return {label, value: null};
      const cutoff = new Date(latest.date);
      cutoff.setUTCDate(cutoff.getUTCDate() - days);
      const priorDate = cutoff.toISOString().slice(0, 10);
      const prior = prices.filter(point => point.date <= priorDate).at(-1);
      const age = prior ? (cutoff.valueOf() - Date.parse(prior.date)) / 86_400_000 : Infinity;
      return {label, value: prior && age <= 7 ? (latest.price / prior.price - 1) * 100 : null};
    });
  });
  readonly rangePosition = computed(() => {
    const low = this.metrics()['52WeekLow'], high = this.metrics()['52WeekHigh'], price = this.current()?.price;
    return price != null && low > 0 && high > low ? Math.max(0, Math.min(100, (price - low) / (high - low) * 100)) : null;
  });
  readonly reportsPerformance = computed(() => this.reportChart(['revenue', 'grossProfit', 'netIncome']));
  readonly reportsHealth = computed(() => this.reportChart(['assets', 'liabilities', 'equity']));
  readonly reportsCash = computed(() => this.reportChart(['cashDividends', 'buybacks']));
  readonly cashVsEarnings = computed(() => [...this.statements()].reverse().flatMap(report => {
    const income = report.amounts['netIncome'], operating = report.amounts['operatingCash'];
    const capex = report.amounts['capitalSpending'], currency = this.reportCurrency();
    const cash = operating && capex && operating.currency === currency && capex.currency === currency ?
      operating.value - Math.abs(capex.value) : null;
    const earnings = income?.currency === currency ? income?.value ?? null : null;
    return cash !== null || earnings !== null ? [{label: report.date.slice(0, 4), values: [cash, earnings]}] : [];
  }));
  readonly reportCurrency = computed(() => {
    const latest = this.latestReport();
    return latest ? Object.values(latest.amounts)[0]?.currency : undefined;
  });
  readonly earningsChart = computed(() => [...(this.data()?.earnings ?? [])].reverse().map(row =>
    ({label: this.periodLabel(row.date), values: [row.actual ?? null, row.estimate ?? null]})));
  readonly dividendChart = computed(() => [...(this.data()?.dividends ?? [])].slice(0, 12).reverse().map(row =>
    ({label: this.periodLabel(row.date), values: [row.amount]})));
  readonly epsOutlook = computed(() => (this.data()?.epsForecasts ?? []).map(row =>
    ({label: row.date.slice(0, 4), values: [row.epsAvg ?? null, row.epsLow ?? null, row.epsHigh ?? null]})));
  readonly revenueOutlook = computed(() => {
    const rows = this.data()?.revenueForecasts ?? [];
    const base = rows.find(row => (row.revenueAvg ?? 0) > 0)?.revenueAvg;
    return base ? rows.map(row => ({label: row.date.slice(0, 4), values: [
      row.revenueAvg == null ? null : (row.revenueAvg / base - 1) * 100,
    ]})) : [];
  });
  readonly scenario = computed(() => {
    const eps = this.metrics()['epsTTM'];
    const multiple = this.scenarioPE() ?? (this.metrics()['peTTM'] > 0 ? Math.round(this.metrics()['peTTM'] * 2) / 2 : 20);
    const bounded = Math.min(80, Math.max(5, multiple));
    const sharePrice = this.current()?.price;
    const implied = eps > 0 ? eps * bounded : null;
    return {multiple: bounded, eps, implied, change: implied != null && sharePrice ? (implied / sharePrice - 1) * 100 : null};
  });
  readonly targetDelta = computed(() => {
    const price = this.current()?.price, mean = this.data()?.targets?.targetMean;
    return price && mean != null ? (mean / price - 1) * 100 : null;
  });
  readonly cashPayout = computed(() => {
    const facts = this.latestReport()?.amounts;
    if (!facts) return null;
    const operating = facts['operatingCash'], capex = facts['capitalSpending'];
    return operating && capex && operating.currency === capex.currency ?
      ratio(facts['cashDividends'], {...operating, value: operating.value - Math.abs(capex.value)}) : null;
  });
  readonly outcomes = computed(() => {
    const current = this.latestReport(), prior = this.statements()[1];
    const earnings = this.data()?.earnings?.[0];
    if (!current) return [];
    const result = [];
    const recentRevenue = current.amounts['revenue'];
    const olderRevenue = prior?.amounts['revenue'];
    const change = ratio(recentRevenue, olderRevenue);
    if (change !== null) result.push({label: 'Annual revenue growth', value: this.signed(change - 100), tone: Math.sign(change - 100)});
    const margin = ratio(current.amounts['netIncome'], recentRevenue);
    const priorMargin = ratio(prior?.amounts['netIncome'], olderRevenue);
    if (margin !== null) result.push({label: 'Annual net margin', value: this.metric(margin, 'percent'),
      tone: priorMargin === null ? 0 : Math.sign(margin - priorMargin)});
    if (earnings?.actual != null && earnings.estimate != null) {
      result.push({label: 'Latest quarterly EPS vs. estimate', value: earnings.actual >= earnings.estimate ? 'Met or beat' : 'Missed',
        tone: Math.sign(earnings.actual - earnings.estimate)});
    }
    return result;
  });
  readonly breakdown = computed(() => {
    const amounts = this.report()?.amounts ?? {};
    const revenue = amounts['revenue'];
    if (!revenue || revenue.value <= 0) return [];
    return [
      ['revenue', 'Revenue'], ['costOfRevenue', 'Cost of revenue'], ['grossProfit', 'Gross profit'],
      ['researchExpense', 'Research and development'], ['sellingExpense', 'Selling and administrative'],
      ['operatingIncome', 'Operating income'], ['netIncome', 'Net income'],
    ].map(([key, label]) => ({
      key, label, value: this.amount(amounts[key]), width: ratio(amounts[key], revenue),
    }));
  });
  readonly overviewTopics = computed(() => {
    const metrics = this.metrics();
    return [
      {id: 'valuation', label: 'Valuation', value: this.metric(metrics['peTTM'], 'multiple'), detail: 'Trailing P/E'},
      {id: 'growth', label: 'Growth outlook', value: this.metric(this.data()?.epsForecasts?.[0]?.epsAvg, 'price'), detail: 'Next fiscal EPS estimate'},
      {id: 'performance', label: 'Past performance', value: this.amount(this.latestReport()?.amounts['revenue']), detail: 'Reported annual revenue'},
      {id: 'health', label: 'Financial health', value: this.metric(metrics['currentRatioAnnual'], 'multiple'), detail: 'Current ratio'},
      {id: 'dividends', label: 'Dividends', value: this.metric(metrics['dividendYieldIndicatedAnnual'], 'percent'), detail: 'Indicated yield'},
    ] as const;
  });

  constructor() {
    effect(() => {
      const profile = this.store.activeId();
      const owner = this.store.isOwner();
      this.symbol();
      this.currency();
      if (profile && owner && this.valid()) untracked(() => void this.research.load());
    });
    effect(() => {
      if (this.page()) this.viewport.scrollToPosition([0, 0]);
    });
    effect(() => {
      this.symbol();
      this.currency();
      untracked(() => {
        this.detailPeriod.set('');
        this.scenarioPE.set(null);
      });
    });
  }

  routeTo(page: ResearchPage, symbol = this.symbol()): string[] {
    return page === 'overview' ? ['/investments/company', symbol] : ['/investments/company', symbol, page];
  }

  rows(group: keyof typeof metricGroups) {
    return (metricGroups[group] as MetricSpec[]).map(([key, label, format]) => ({label, value: this.metric(this.metrics()[key], format)}));
  }

  coverage(dataset: Dataset): Coverage {
    return this.data()?.coverage?.[dataset] ?? 'missing';
  }

  amount(value: Amount | undefined): string | null {
    return value ? compact.format(value.value) + ' ' + value.currency : null;
  }

  metric(value: number | null | undefined, format: MetricFormat): string | null {
    if (value == null) return null;
    if (format === 'price') return formatPrice(value, this.currency());
    const suffix = format === 'percent' ? '%' : format === 'multiple' ? '×' : '';
    return decimal.format(value) + suffix;
  }

  signed(value: number | null): string | null {
    return value == null ? null : (value > 0 ? '+' : '') + this.metric(value, 'percent');
  }

  private reportChart(keys: string[]): ResearchPoint[] {
    return [...this.statements()].reverse().map(row => ({
      label: row.date.slice(0, 4),
      values: keys.map(key => {
        const item = row.amounts[key];
        return item?.currency === this.reportCurrency() ? item?.value ?? null : null;
      }),
    }));
  }

  private periodLabel(date: string): string {
    return new Intl.DateTimeFormat('en-US', {month: 'short', year: '2-digit', timeZone: 'UTC'}).format(new Date(date));
  }
}
