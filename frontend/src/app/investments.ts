import { FormSelect } from './form-select';
import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';
import { dateLabel, money } from './finance';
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
  readonly chartCurrency = signal('');
  readonly activeHolding = signal<Holding | null>(null);
  readonly company = signal<CompanyResult | null>(null);
  readonly companyLoading = signal(false);
  readonly detail = new WorkflowResource<Portfolio>(this.store, () => this.path());
  readonly accounts = computed(() => this.store.profile().accounts.filter(account => account.hasInvestmentFeed));
  readonly data = this.detail.data;
  readonly primary = computed(() => {
    const display = this.data()?.display;
    return display?.currency === this.store.primaryCurrency() ? display : null;
  });
  readonly series = computed(() => {
    const display = this.primary();
    return display?.history.length ? {[display.currency]: display.history} : this.data()?.history ?? {};
  });
  readonly currencies = computed(() => Object.keys(this.series()).sort());
  readonly currency = computed(() => this.currencies().includes(this.chartCurrency()) ? this.chartCurrency() : this.currencies()[0] ?? 'USD');
  readonly history = computed(() => {
    const points = this.series()[this.currency()] ?? [];
    if (!points.length) return [];
    const cutoff = new Date(points[points.length - 1].date);
    cutoff.setUTCDate(cutoff.getUTCDate() - this.range());
    return points.filter(point => point.date >= cutoff.toISOString().slice(0, 10));
  });
  readonly change = computed(() => {
    const points = this.history();
    return points.length > 1 ? points[points.length - 1].balance - points[0].balance : 0;
  });
  /** Positive holdings per currency, merged by symbol: the six largest, then the rest as Other. */
  readonly allocation = computed(() => {
    const groups = new Map<string, Map<string, number>>();
    for (const holding of this.data()?.holdings ?? []) {
      const display = this.displayHolding(holding);
      const value = Number(display.marketValue);
      if (!(value > 0)) continue;
      const symbols = groups.get(display.currency) ?? new Map<string, number>();
      symbols.set(holding.symbol, (symbols.get(holding.symbol) ?? 0) + value);
      groups.set(display.currency, symbols);
    }
    return [...groups].sort(([a], [b]) => a.localeCompare(b)).map(([currency, symbols]) => {
      const ranked = [...symbols].sort((a, b) => b[1] - a[1]);
      const total = ranked.reduce((sum, [, value]) => sum + value, 0);
      const rest = ranked.slice(6).reduce((sum, [, value]) => sum + value, 0);
      const parts = [...ranked.slice(0, 6), ...(rest ? [['Other', rest] as [string, number]] : [])]
        .map(([label, value], index) => ({label, share: value / total * 100, color: allocationColors[index]}));
      return {currency, total, parts};
    });
  });
  readonly charts = [{label: '1M', days: 30}, {label: '3M', days: 90}, {label: '1Y', days: 365}];
  readonly date = dateLabel;
  readonly money = money;
  readonly entries = Object.entries;
  private profileId = '';

  constructor() {
    effect(() => {
      const profile = this.store.activeId();
      this.store.primaryCurrency();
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
    const display = this.displayHolding(holding);
    const total = this.allocation().find(group => group.currency === display.currency)?.total ?? 0;
    const value = Number(display.marketValue);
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

  price(value: string | null, currency: string, signed = false): string {
    return value === null ? '—' : this.priceFormatter(currency, signed).format(Number(value));
  }

  gainAmount(value: string, currency: string): string {
    return this.priceFormatter(currency, true).formatToParts(Number(value))
      .filter(part => part.type !== 'currency' && part.type !== 'literal')
      .map(part => part.value).join('');
  }

  private priceFormatter(currency: string, signed: boolean): Intl.NumberFormat {
    return new Intl.NumberFormat('en-US', {
      style: 'currency', currency, maximumFractionDigits: 6, signDisplay: signed ? 'exceptZero' : 'auto',
    });
  }

  companySummary(profile: Company): string {
    return [profile.exchangeFullName, profile.industry, profile.country].filter(Boolean).join(' · ');
  }

  private path(): string {
    return '/investments' + (this.account() ? '?account=' + encodeURIComponent(this.account()) : '');
  }
}

