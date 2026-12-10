import { NgTemplateOutlet } from '@angular/common';
import { FormSelect } from './form-select';
import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { dateLabel, formatDecimal, formatPrice, money, priceFormatter } from './finance';
import { NetWorthChart } from './net-worth-chart';
import { PreviewStore } from './preview-store';
import { Modal, PageTitle } from './ui';
import { Holding, HoldingAmount, HoldingFacts, researchCurrency } from './holding-facts';
import { WorkflowResource } from './workflow-tools';

const allocationColors = [1, 2, 3, 4, 5, 6, 7].map(step => `var(--series-${step})`);

type PrimaryGains = Record<string, string> | null;

interface Point { date: string; balance: number; }
interface Portfolio {
  accounts: {id: string; name: string}[];
  balances: (Point & {currency: string})[];
  history: Record<string, Point[]>;
  holdings: Holding[];
  realized: Record<string, string>;
  unrealized: Record<string, string>;
  display?: {currency: string; history: Point[]; unrealized: PrimaryGains; realized: PrimaryGains};
  tradeCount: number;
  earliestTrade: string | null;
  coverage: {account: string; name: string; manual: boolean; holdingsDate: string | null; tradesThrough: string | null; issue: string | null}[];
}
interface SearchResult {
  matches: {symbol: string; name: string; currency: string}[];
  stale: boolean;
}

@Component({
  selector: 'daymark-investments',
  imports: [FormSelect, HoldingFacts, Modal, NetWorthChart, NgTemplateOutlet, PageTitle, RouterLink],
  templateUrl: './investments.html',
  styleUrl: './investments.css',
})
export default class Investments {
  readonly store = inject(PreviewStore);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly accountFromRoute = this.route.snapshot.queryParamMap.get('account') ?? '';
  readonly account = signal(this.accountFromRoute);
  readonly range = signal(90);
  readonly activeHolding = signal<Holding | null>(null);
  readonly searchQuery = signal('');
  readonly companies = new WorkflowResource<SearchResult>(this.store,
    () => '/investments/company-search?' + new URLSearchParams({query: this.searchQuery()}));
  readonly researchCurrency = researchCurrency;
  readonly detail = new WorkflowResource<Portfolio>(this.store, () => this.path());
  readonly accounts = computed(() => this.store.profile().accounts.filter(account => account.hasInvestmentFeed));
  readonly data = this.detail.data;
  readonly primary = computed(() => {
    const display = this.data()?.display;
    return display?.currency === this.store.configuredCurrency() ? display : null;
  });
  readonly history = computed(() => {
    const display = this.primary();
    const latest = display?.history.at(-1);
    if (!display || !latest) return null;
    const cutoff = new Date(latest.date);
    cutoff.setUTCDate(cutoff.getUTCDate() - this.range());
    const points = display.history.filter(point => point.date >= cutoff.toISOString().slice(0, 10));
    return {currency: display.currency, latest, points, change: latest.balance - points[0].balance};
  });
  readonly positiveHoldings = computed(() => (this.data()?.holdings ?? []).filter(row => Number(row.marketValue) > 0));
  /** Positive holdings in the primary currency, grouped by currency and symbol across accounts. */
  readonly allocation = computed(() => {
    const currency = this.store.configuredCurrency();
    const symbols = new Map<string, {label: string; value: number}>();
    for (const holding of this.positiveHoldings()) {
      const display = holding.display;
      if (!display || display.currency !== currency || display.marketValue === null) return null;
      const key = holding.symbol + '/' + (holding.marketUnit ?? holding.currency);
      const value = (symbols.get(key)?.value ?? 0) + Number(display.marketValue);
      symbols.set(key, {label: holding.symbol, value});
    }
    const ranked = [...symbols.values()].sort((a, b) => b.value - a.value);
    const total = ranked.reduce((sum, row) => sum + row.value, 0);
    if (!(total > 0)) return null;
    const rest = ranked.slice(6).reduce((sum, row) => sum + row.value, 0);
    const parts = [...ranked.slice(0, 6), ...(rest ? [{label: 'Other', value: rest}] : [])]
      .map(({label, value}, index) => ({label, share: value / total * 100, color: allocationColors[index]}));
    return {currency, total, parts};
  });
  readonly charts = [{label: '1M', days: 30}, {label: '3M', days: 90}, {label: '1Y', days: 365}];
  readonly date = dateLabel;
  readonly decimal = formatDecimal;
  readonly price = formatPrice;
  readonly money = money;
  readonly entries = Object.entries;
  private profileId = '';

  constructor() {
    effect(() => {
      const profile = this.store.activeId();
      this.store.configuredCurrency();
      const owner = this.store.isOwner();
      this.store.bankStatus().find(item => item.environment === 'ibkr')?.lastImportAt;
      untracked(() => {
        if (profile !== this.profileId) {
          this.account.set(this.profileId ? '' : this.accountFromRoute);
          this.profileId = profile;
          this.searchQuery.set('');
          this.closeHolding();
        }
        if (owner) void this.detail.load();
      });
    });
  }

  chooseAccount(id: string): void {
    this.closeHolding();
    this.account.set(id);
    void this.router.navigate([], {relativeTo: this.route, queryParams: {account: id || null}, replaceUrl: true});
    if (this.store.isOwner()) void this.detail.load();
  }

  openHolding(holding: Holding): void {
    this.closeHolding();
    this.activeHolding.set(holding);
  }

  closeHolding(): void {
    this.activeHolding.set(null);
  }

  searchCompanies(event: Event, value: string): void {
    event.preventDefault();
    const query = value.trim();
    if (!query) {
      this.searchQuery.set('');
      return;
    }
    this.searchQuery.set(query);
    void this.companies.load();
  }

  /** A holding's share of the positive holdings in its own currency, as a percentage. */
  shareOf(holding: Holding): number | null {
    const allocation = this.allocation();
    const total = allocation?.total ?? 0;
    const value = holding.display?.currency === allocation?.currency ? Number(holding.display?.marketValue) : 0;
    return value > 0 && total > 0 ? value / total * 100 : null;
  }

  displayHolding(holding: Holding): Holding | NonNullable<Holding['display']> {
    const display = holding.display;
    return display && display.currency === this.store.primaryCurrency() ? display : holding;
  }

  holdingPrice(holding: Holding, field: HoldingAmount, signed = false): string {
    const display = this.displayHolding(holding);
    return this.price(display[field], display.currency, signed);
  }

  /** Unrealized gain as a signed percentage of cost basis, or blank when the basis is unknown. */
  returnOf(holding: Holding): string {
    const basis = Number(holding.costBasis);
    if (holding.costBasis === null || holding.unrealizedPnl === null || !(basis > 0)) return '';
    const rate = Number(holding.unrealizedPnl) / basis * 100;
    return (rate > 0 ? '+' : rate < 0 ? '-' : '') + Math.abs(rate).toFixed(1) + '%';
  }

  percent(value: number): string { return value.toFixed(1) + '%'; }

  gainAmount(value: string, currency: string): string {
    return priceFormatter(currency, true).formatToParts(Number(value))
      .filter(part => part.type !== 'currency' && part.type !== 'literal')
      .map(part => part.value).join('');
  }

  private path(): string {
    return '/investments' + (this.account() ? '?account=' + encodeURIComponent(this.account()) : '');
  }
}

