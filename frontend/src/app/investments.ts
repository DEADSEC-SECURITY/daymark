import { FormSelect } from './form-select';
import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';
import { dateLabel, money } from './finance';
import { NetWorthChart } from './net-worth-chart';
import { PreviewStore } from './preview-store';
import { Modal, PageTitle } from './ui';
import { WorkflowResource } from './workflow-tools';

interface Holding {
  id: string; account: string; accountName: string; symbol: string; description: string; currency: string;
  quantity: string; quote: string | null; marketValue: string; costBasis: string | null;
  unrealizedPnl: string | null; asOf: string;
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
  tradeCount: number;
  earliestTrade: string | null;
  coverage: {account: string; name: string; manual: boolean; holdingsDate: string | null; tradesThrough: string | null; issue: string | null}[];
}
interface Company {
  companyName: string; sector?: string; industry?: string; exchangeFullName?: string;
  description?: string; country?: string; ceo?: string; website?: string;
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
  readonly manualAccount = computed(() => this.accounts().find(account => account.isManual && (!this.account() || account.id === this.account())));
  readonly data = this.detail.data;
  readonly currencies = computed(() => Object.keys(this.data()?.history ?? {}).sort());
  readonly currency = computed(() => this.currencies().includes(this.chartCurrency()) ? this.chartCurrency() : this.currencies()[0] ?? 'USD');
  readonly history = computed(() => {
    const points = this.data()?.history[this.currency()] ?? [];
    if (!points.length) return [];
    const cutoff = new Date(points[points.length - 1].date);
    cutoff.setUTCDate(cutoff.getUTCDate() - this.range());
    return points.filter(point => point.date >= cutoff.toISOString().slice(0, 10));
  });
  readonly charts = [{label: '1M', days: 30}, {label: '3M', days: 90}, {label: '1Y', days: 365}];
  readonly date = dateLabel;
  readonly money = money;
  readonly entries = Object.entries;
  private profileId = '';

  constructor() {
    effect(() => {
      const profile = this.store.activeId();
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
      const params = new URLSearchParams({symbol: holding.symbol, currency: holding.currency});
      const result = await this.store.api.profile<CompanyResult>(profile, 'GET', '/investments/company?' + params);
      if (this.activeHolding() === holding) this.company.set(result);
    } catch {
      if (this.activeHolding() === holding) this.company.set({status: 'unavailable', profile: null});
    } finally {
      if (this.activeHolding() === holding) this.companyLoading.set(false);
    }
  }

  price(value: string | null, currency: string, signed = false): string {
    return value === null ? '—' : new Intl.NumberFormat('en-US', {
      style: 'currency', currency, maximumFractionDigits: 6, signDisplay: signed ? 'exceptZero' : 'auto',
    }).format(Number(value));
  }

  companySummary(profile: Company): string {
    return [profile.exchangeFullName, profile.sector, profile.industry, profile.country].filter(Boolean).join(' · ');
  }

  private path(): string {
    return '/investments' + (this.account() ? '?account=' + encodeURIComponent(this.account()) : '');
  }
}

