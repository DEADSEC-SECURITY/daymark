import { FormSelect } from './form-select';
import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';
import { dateLabel, formatDecimal, formatPrice, money, priceFormatter } from './finance';
import { NetWorthChart } from './net-worth-chart';
import { PreviewStore } from './preview-store';
import { Modal, PageTitle } from './ui';
import { WorkflowResource } from './workflow-tools';

const allocationColors = ['#17604b', '#53ac9a', '#0c7970', '#9fd0c4', '#7a8f84', '#c8ddd2', '#cad3cb'];

type HoldingAmount = 'marketValue' | 'quote' | 'costBasis' | 'unrealizedPnl';
type PrimaryGains = Record<string, string> | null;

interface Holding {
  id: string; account: string; accountName: string; symbol: string; description: string; currency: string;
  quantity: string; quote: string | null; marketValue: string; costBasis: string | null;
  unrealizedPnl: string | null; asOf: string; marketUnit?: string; fxRateDate?: string;
  display?: Record<HoldingAmount, string | null> & {currency: string};
  originalValue?: {amount: string; currency: string; recordedAt: string; rateDate: string | null};
  pricing?: 'manual' | 'market'; assetType?: 'equity' | 'commodity' | 'custom';
}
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
interface Company {
  companyName: string; industry?: string; exchangeFullName?: string; country?: string; ipoDate?: string; website?: string;
}
type CompanyResult = {status: 'available' | 'unconfigured' | 'unavailable'; profile: Company | null};

@Component({
  selector: 'daymark-investments',
  imports: [FormSelect, Modal, NetWorthChart, PageTitle, RouterLink],
  templateUrl: './investments.html',
  styleUrl: './investments.css',
})
export default class Investments {
  readonly store = inject(PreviewStore);
  readonly account = signal('');
  readonly range = signal(90);
  readonly activeHolding = signal<Holding | null>(null);
  readonly company = signal<CompanyResult | null>(null);
  readonly companyLoading = signal(false);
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
          this.profileId = profile;
          this.account.set('');
          this.closeHolding();
        }
        if (owner) void this.detail.load();
      });
    });
  }

  chooseAccount(id: string): void {
    this.closeHolding();
    this.account.set(id);
    if (this.store.isOwner()) void this.detail.load();
  }

  openHolding(holding: Holding): void {
    this.closeHolding();
    this.activeHolding.set(holding);
  }

  closeHolding(): void {
    this.activeHolding.set(null);
    this.company.set(null);
    this.companyLoading.set(false);
  }

  async loadCompany(): Promise<void> {
    const holding = this.activeHolding();
    const profile = this.store.activeId();
    if (!holding || this.companyLoading()) return;
    this.companyLoading.set(true);
    try {
      const currency = holding.fxRateDate && holding.marketUnit ? holding.marketUnit : holding.currency;
      const params = new URLSearchParams({symbol: holding.symbol, currency});
      const result = await this.store.api.profile<CompanyResult>(profile, 'GET', '/investments/company?' + params);
      if (this.activeHolding() === holding) this.company.set(result);
    } catch {
      if (this.activeHolding() === holding) this.company.set({status: 'unavailable', profile: null});
    } finally {
      if (this.activeHolding() === holding) this.companyLoading.set(false);
    }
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

  companySummary(profile: Company): string {
    return [profile.exchangeFullName, profile.industry, profile.country].filter(Boolean).join(' · ');
  }

  private path(): string {
    return '/investments' + (this.account() ? '?account=' + encodeURIComponent(this.account()) : '');
  }
}

