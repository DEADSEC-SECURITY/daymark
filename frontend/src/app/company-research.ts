import { DatePipe } from '@angular/common';
import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { dateLabel, formatPrice } from './finance';
import { Holding, HoldingFacts } from './holding-facts';
import { NetWorthChart } from './net-worth-chart';
import { PreviewStore } from './preview-store';
import { WorkflowResource } from './workflow-tools';

interface Company {
  companyName: string; exchangeFullName?: string; industry?: string; country?: string; ipoDate?: string;
  website?: string; marketCapitalization?: number; shareOutstanding?: number;
}

interface Research {
  status: 'available' | 'unconfigured' | 'unavailable' | 'pending' | 'temporary';
  profile: Company | null;
  positions: Holding[];
  updatedAt?: string;
  stale?: boolean;
  metrics?: Record<string, number>;
  prices?: {date: string; price: number; quotedAt: string}[];
  earnings?: {date: string; actual?: number; estimate?: number; surprisePercent?: number}[];
  recommendations?: {date: string; strongBuy?: number; buy?: number; hold?: number; sell?: number; strongSell?: number}[];
  news?: {url: string; headline: string; publishedAt: string; publisher: string}[];
}

type MetricFormat = 'multiple' | 'percent' | 'price' | 'number';
type Metric = [key: string, label: string, format: MetricFormat];

const financialGroups: {title: string; metrics: Metric[]}[] = [
  {title: 'Valuation', metrics: [
    ['peTTM', 'P/E · TTM', 'multiple'], ['psTTM', 'Price / sales · TTM', 'multiple'],
    ['pbAnnual', 'Price / book', 'multiple'], ['pfcfShareTTM', 'Price / free cash flow · TTM', 'multiple'],
    ['epsTTM', 'EPS · TTM', 'price'], ['beta', 'Beta', 'number'],
  ]},
  {title: 'Growth and returns', metrics: [
    ['revenueGrowthTTMYoy', 'Revenue growth · YoY', 'percent'], ['epsGrowthTTMYoy', 'EPS growth · YoY', 'percent'],
    ['revenueGrowth5Y', 'Revenue growth · 5 years', 'percent'], ['epsGrowth5Y', 'EPS growth · 5 years', 'percent'],
    ['13WeekPriceReturnDaily', 'Price return · 13 weeks', 'percent'], ['52WeekPriceReturnDaily', 'Price return · 52 weeks', 'percent'],
  ]},
  {title: 'Profitability', metrics: [
    ['grossMarginTTM', 'Gross margin · TTM', 'percent'], ['operatingMarginTTM', 'Operating margin · TTM', 'percent'],
    ['netProfitMarginTTM', 'Net margin · TTM', 'percent'], ['roeTTM', 'Return on equity · TTM', 'percent'],
    ['roaTTM', 'Return on assets · TTM', 'percent'], ['roiTTM', 'Return on investment · TTM', 'percent'],
  ]},
  {title: 'Financial health', metrics: [
    ['currentRatioAnnual', 'Current ratio', 'multiple'], ['quickRatioAnnual', 'Quick ratio', 'multiple'],
    ['totalDebt/totalEquityAnnual', 'Debt / equity', 'multiple'], ['longTermDebt/equityAnnual', 'Long-term debt / equity', 'multiple'],
    ['netInterestCoverageAnnual', 'Interest coverage', 'multiple'],
  ]},
  {title: 'Dividends', metrics: [
    ['dividendYieldIndicatedAnnual', 'Indicated yield', 'percent'], ['dividendPerShareAnnual', 'Dividend per share · annual', 'price'],
    ['payoutRatioTTM', 'Payout ratio · TTM', 'percent'], ['dividendGrowthRate5Y', 'Dividend growth · 5 years', 'percent'],
  ]},
];

const ranges = [{label: '1M', days: 30}, {label: '3M', days: 90}, {label: '1Y', days: 365}];
const compact = new Intl.NumberFormat('en-US', {notation: 'compact', maximumFractionDigits: 2});
const decimal = new Intl.NumberFormat('en-US', {maximumFractionDigits: 2});

@Component({
  selector: 'daymark-company-research',
  imports: [DatePipe, HoldingFacts, NetWorthChart, RouterLink],
  templateUrl: './company-research.html',
  styleUrl: './company-research.css',
})
export default class CompanyResearch {
  readonly store = inject(PreviewStore);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly params = toSignal(this.route.paramMap, {requireSync: true});
  private readonly query = toSignal(this.route.queryParamMap, {requireSync: true});
  readonly symbol = computed(() => (this.params().get('symbol') ?? '').toUpperCase());
  readonly currency = computed(() => (this.query().get('currency') ?? 'USD').toUpperCase());
  readonly account = computed(() => this.query().get('account'));
  readonly sectionPath = computed(() => this.router.serializeUrl(this.router.createUrlTree(
    ['/investments/company', this.params().get('symbol')], {queryParams: Object.fromEntries(
      this.query().keys.map(key => [key, this.query().getAll(key)]),
    )},
  )));
  readonly valid = computed(() => /^[A-Z0-9][A-Z0-9.\-]{0,23}$/.test(this.symbol()) && /^[A-Z]{3}$/.test(this.currency()));
  readonly research = new WorkflowResource<Research>(this.store, () =>
    '/investments/research?' + new URLSearchParams({symbol: this.symbol(), currency: this.currency()}));
  readonly data = this.research.data;
  readonly profile = computed(() => this.data()?.profile);
  readonly positions = computed(() => this.data()?.positions ?? []);
  readonly name = computed(() => this.profile()?.companyName || this.positions()[0]?.description || this.symbol());
  readonly meta = computed(() => {
    const profile = this.profile();
    return [this.symbol(), profile?.exchangeFullName, profile?.industry, profile?.country].filter(Boolean).join(' · ');
  });
  readonly current = computed(() => this.data()?.prices?.at(-1));
  readonly range = signal(90);
  readonly ranges = ranges;
  readonly history = computed(() => {
    const latest = this.current();
    if (!latest) return [];
    const cutoff = new Date(latest.date);
    cutoff.setUTCDate(cutoff.getUTCDate() - this.range());
    const date = cutoff.toISOString().slice(0, 10);
    return (this.data()?.prices ?? []).filter(point => point.date >= date)
      .map(point => ({date: point.date, balance: Math.round(point.price * 100)}));
  });
  readonly rangeChange = computed(() => {
    const points = this.history();
    return points.length > 1 ? (points.at(-1)!.balance / points[0].balance - 1) * 100 : null;
  });
  readonly overview = computed(() => {
    const metrics = this.data()?.metrics ?? {};
    const cap = this.profile()?.marketCapitalization;
    const shares = this.profile()?.shareOutstanding;
    return [
      {label: 'Market cap', value: cap == null ? '—' : compact.format(cap * 1_000_000) + ' ' + this.currency()},
      {label: 'P/E · TTM', value: this.metric(metrics['peTTM'], 'multiple')},
      {label: 'Indicated dividend yield', value: this.metric(metrics['dividendYieldIndicatedAnnual'], 'percent')},
      {label: '52-week range', value: metrics['52WeekLow'] == null || metrics['52WeekHigh'] == null ? '—' :
        formatPrice(metrics['52WeekLow'], this.currency()) + ' – ' + formatPrice(metrics['52WeekHigh'], this.currency())},
      {label: 'Shares outstanding', value: shares == null ? '—' : compact.format(shares * 1_000_000)},
    ];
  });
  readonly groups = computed(() => {
    const metrics = this.data()?.metrics ?? {};
    return financialGroups.map(group => ({
      title: group.title,
      rows: group.metrics.filter(([key]) => metrics[key] != null)
        .map(([key, label, format]) => ({label, value: this.metric(metrics[key], format)})),
    })).filter(group => group.rows.length);
  });
  readonly recommendations = computed(() => this.data()?.recommendations?.[0]);
  readonly date = dateLabel;
  readonly price = formatPrice;

  constructor() {
    effect(() => {
      const profile = this.store.activeId();
      const owner = this.store.isOwner();
      this.symbol();
      this.currency();
      if (profile && owner && this.valid()) untracked(() => void this.research.load());
    });
  }

  metric(value: number | null | undefined, format: MetricFormat): string {
    if (value == null) return '—';
    if (format === 'price') return formatPrice(value, this.currency());
    const suffix = format === 'percent' ? '%' : format === 'multiple' ? '×' : '';
    return decimal.format(value) + suffix;
  }
}
