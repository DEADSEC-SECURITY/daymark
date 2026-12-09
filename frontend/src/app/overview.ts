import { NgTemplateOutlet } from '@angular/common';
import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { isCreditCard } from './card-rewards';
import { CardRewardsGuide } from './card-rewards-guide';
import { Icon } from './icon';
import { NetWorthChart } from './net-worth-chart';
import { PreviewStore } from './preview-store';
import type { RecurringEvent } from './recurring';
import { Shell } from './shell';
import { TransactionTable } from './transaction-table';
import { PageTitle } from './ui';
import { categoryLabel, dateLabel, money, totals, type Account, type DisplayValue, type Transaction } from './finance';
import { dateKey, dayLabel, WorkflowResource } from './workflow-tools';

const kindLabels = {checking: 'Checking', savings: 'Savings', investment: 'Investments', other: 'Other',
  credit: 'Credit cards', loan: 'Loans'};
const assetColors = ['#17604b', '#53ac9a', '#0c7970', '#9fd0c4', '#cad3cb'];
const liabilityColors = ['#a2632d', '#d6a273', '#e6c9ae'];

interface Point { date: string; balance: number }
interface Balance { currency: string; cash: number; cards: number; netWorth: number }
interface CombinedNetWorth extends Balance { rateDate: string; history: Point[] }
interface OverviewData { history: Record<string, Point[]>; combined: CombinedNetWorth | null; events: (RecurringEvent & {displayValue?: DisplayValue | null})[];
  review: { count: number; rows: Omit<Transaction, 'icon'>[] } | null }

@Component({
  selector: 'daymark-overview',
  imports: [CardRewardsGuide, Icon, NetWorthChart, NgTemplateOutlet, PageTitle, RouterLink, TransactionTable],
  template: `
    <daymark-page-title title="Overview" [context]="context()">
      @if (store.isOwner()) {
        <button type="button" class="button" (click)="shell.openConnection()"><svg lucideIcon="plus"></svg>Add account</button>
      }
    </daymark-page-title>
    @if (insights.error()) { <p class="form-error" role="alert">{{ insights.error() }} <button class="text-action" type="button" (click)="insights.load()">Retry</button></p> }
    <div class="overview-grid">
      <div class="overview-main">
        <section class="panel overview-worth" aria-labelledby="worth-title">
          <header class="overview-worth-head">
            <div class="hero-metric metric">
              <h2 id="worth-title">Net worth</h2>
              @if (headline(); as total) {
                <ng-container [ngTemplateOutlet]="worthMetric" [ngTemplateOutletContext]="{$implicit: total}" />
                @if (balances().length > 1) { <span class="secondary">All accounts · {{ total.balance.currency }}</span> }
              }
            </div>
            <div class="overview-controls">
              @if (!waitingForRates() && worthViews().length) {
                <div class="segments" role="group" aria-label="Net worth history range">
                  @for (option of ranges; track option.value) {
                    <button type="button" [attr.aria-pressed]="range() === option.value" (click)="range.set(option.value)">{{ option.label }}</button>
                  }
                </div>
              }
            </div>
          </header>
          @if (waitingForRates()) {
            <p class="empty" role="status">Loading combined net worth…</p>
          } @else if (worthViews().length) {
            @if (allAccountsTotal(); as estimate) {
              <p class="secondary overview-fx">Estimated using <a href="https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html"
                target="_blank" rel="noopener noreferrer">ECB exchange rates</a> for {{ date(estimate.rateDate) }}.</p>
            } @else if (!insights.loading() && (balances().length > 1 || (store.primaryCurrency() && hasUnconvertedBalance()))) {
              <p class="secondary overview-fx">Combined net worth is unavailable. Showing original currencies.</p>
            }
            @for (view of worthViews(); track view.balance.currency) {
              @let row = view.balance;
              <div class="worth-series" [class.worth-series-native]="worthViews().length > 1">
                @if (worthViews().length > 1) {
                  <div class="hero-metric metric">
                    <h3>{{ row.currency }}</h3>
                    <ng-container [ngTemplateOutlet]="worthMetric" [ngTemplateOutletContext]="{$implicit: view}" />
                  </div>
                }
                @if (!store.live || view.points.length > 1) {
                  <daymark-net-worth-chart [label]="'Net worth in ' + row.currency" [netWorth]="row.netWorth" [range]="range() || 12"
                    [history]="store.live ? view.points : null" [currency]="row.currency" />
                } @else {
                  <div class="overview-history-empty">
                    <p class="secondary">{{ insights.loading() ? 'Loading balance history…' : combined() ?
                      'Combined history appears after balances in every currency are available for two dates.' :
                      'Balance history appears after two dates have synced across your accounts.' }}</p>
                  </div>
                }
                <div class="overview-split">
                  @for (side of view.composition; track side.label) {
                    <div class="overview-tile">
                      <p class="overview-tile-head"><span>{{ side.label }}</span><strong>{{ money(side.total, false, row.currency) }}</strong></p>
                      @if (side.parts.length) {
                        <div class="overview-tile-bar" aria-hidden="true">
                          @for (part of side.parts; track part.label) { <span [style.flex-grow]="part.amount" [style.background]="part.color"></span> }
                        </div>
                        <ul class="overview-tile-legend">
                          @for (part of side.parts; track part.label) {
                            <li><i [style.background]="part.color"></i>{{ part.label }} {{ money(part.amount, false, row.currency) }}</li>
                          }
                        </ul>
                      }
                    </div>
                  }
                </div>
              </div>
            }
          } @else { <p class="empty">Balances will appear after the first bank sync.</p> }
        </section>
        <section class="panel overview-transactions" aria-labelledby="recent-title">
          <header class="panel-heading"><h2 id="recent-title">Recent transactions</h2>
            <a class="text-action" routerLink="/transactions">View all <svg lucideIcon="arrow-right"></svg></a>
          </header>
          <daymark-transaction-table [profile]="store.profile()" [rows]="recent()" label="Recent transactions"
            [showPending]="false" (picked)="openTransaction($event)" />
        </section>
      </div>
      <div class="overview-side">
        <section class="panel overview-upcoming" aria-labelledby="upcoming-title">
          <header class="panel-heading"><h2 id="upcoming-title">Coming up</h2><span class="secondary">Next 30 days</span></header>
          <ul class="overview-agenda">
            @for (item of agenda(); track item.key) {
              <li>
                <time class="overview-date" [class.notice]="item.statement" [attr.datetime]="item.date">
                  <span>{{ day(item.date, {month: 'short'}) }}</span><strong>{{ day(item.date, {day: 'numeric'}) }}</strong>
                </time>
                <span><strong>{{ item.name }}</strong><small>{{ item.note }}</small></span>
                <span class="amount" [class.inflow]="item.amount > 0">{{ store.displayMoney(item.amount, item.currency, item.displayValue, true) }}</span>
              </li>
            } @empty {
              <li class="empty">Card statements, confirmed bills and subscriptions appear here.</li>
            }
          </ul>
          <a class="text-action" routerLink="/recurring">View recurring <svg lucideIcon="arrow-right"></svg></a>
        </section>
        @if (store.isOwner()) {
          @if (insights.data()?.review; as review) {
            @if (review.count) {
              <section class="panel overview-review" aria-labelledby="review-title">
                <header class="panel-heading"><h2 id="review-title">Needs review</h2>
                  <span class="pill notice">{{ review.count }} {{ review.count === 1 ? 'transaction' : 'transactions' }}</span>
                </header>
                <ul class="workflow-list compact-ledger">
                  @for (row of review.rows; track row.id) {
                    <li><div><strong>{{ row.merchant }}</strong><small>{{ date(row.date) }} · {{ row.categoryId ? categoryName(row.categoryId) : 'Uncategorized' }}</small></div>
                      <span class="amount">{{ store.displayMoney(row.amount, row.currency, row.displayValue, true) }}</span></li>
                  }
                </ul>
                <a class="text-action" routerLink="/review">Open review inbox <svg lucideIcon="arrow-right"></svg></a>
              </section>
            } @else {
              <ng-container [ngTemplateOutlet]="reviewClear" />
            }
          } @else if (insights.loading()) {
            <p class="panel overview-clear secondary" role="status">Loading review inbox…</p>
          } @else if (!insights.error()) {
            <ng-container [ngTemplateOutlet]="reviewClear" />
          }
        }
        <section class="panel overview-accounts" aria-labelledby="accounts-title">
          <header class="panel-heading"><h2 id="accounts-title">Accounts</h2>
            <a class="text-action" routerLink="/accounts">View all <svg lucideIcon="arrow-right"></svg></a>
          </header>
          <ul class="overview-account-list">
            @for (account of accounts(); track account.id) {
              <li><a routerLink="/accounts" [queryParams]="{selected: account.id}">
                <span><strong>{{ account.name }}</strong>
                  <small>{{ account.institution }} ··{{ account.mask }}@if (owed(account)) { · owed }</small></span>
                <span class="amount">{{ account.balance === null ? '—' : store.displayMoney(account.balance, account.currency, account.displayValue) }}</span>
              </a></li>
            } @empty {
              <li class="empty">Connected accounts appear here.</li>
            }
          </ul>
        </section>
        @if (showCardGuide()) { <daymark-card-rewards-guide class="overview-card-guide" [currency]="rewardsCurrency()" /> }
      </div>
    </div>
    <ng-template #worthMetric let-view>
      <strong>{{ money(view.balance.netWorth, false, view.balance.currency) }}</strong>
      @if (view.change; as shift) { <span [class.inflow]="shift > 0">{{ money(shift, true, view.balance.currency) }} over this period</span> }
    </ng-template>
    <ng-template #reviewClear>
      <a class="panel overview-clear" routerLink="/review">
        <span class="overview-clear-mark"><svg lucideIcon="check"></svg></span>
        <span><strong>Review inbox is clear</strong><small>No transactions waiting for review</small></span>
        <svg lucideIcon="arrow-right"></svg>
      </a>
    </ng-template>
  `,
  styles: `
    .overview-fx { margin-top: 8px; font-size: .88rem; }
    .overview-fx a { color: var(--teal); text-decoration: underline; text-underline-offset: 2px; }
    .worth-series-native { border-top: 1px solid var(--line); margin-top: 16px; padding-top: 16px; }
    .worth-series-native h3 { color: var(--muted); font-size: .87rem; }
    .overview-worth .worth-series-native .hero-metric strong { font-size: clamp(1.25rem, 2vw, 1.75rem); }
  `,
})
export default class Overview {
  readonly store = inject(PreviewStore);
  readonly shell = inject(Shell);
  private readonly router = inject(Router);
  readonly insights = new WorkflowResource<OverviewData>(this.store, () => '/overview-insights');
  readonly money = money;
  readonly date = dateLabel;
  readonly day = dayLabel;
  readonly range = signal(6);
  readonly ranges = [{value: 1, label: '1M'}, {value: 6, label: '6M'}, {value: 12, label: '1Y'}, {value: 0, label: 'All'}];
  readonly balances = computed(() => {
    const accounts = this.store.profile().accounts.filter(account => account.balance !== null);
    const currencies = [...new Set(accounts.map(account => account.currency ?? 'USD'))];
    return currencies.map(currency => ({currency, ...totals(accounts.filter(account => (account.currency ?? 'USD') === currency))}));
  });
  readonly allAccountsTotal = computed(() => {
    const display = this.store.currencyDisplay();
    const combined = this.insights.data()?.combined;
    return (display?.enabled || this.balances().length > 1) && combined?.currency === display?.currency ? combined : null;
  });
  readonly combined = computed(() => this.store.primaryCurrency() ? this.allAccountsTotal() : null);
  readonly waitingForRates = computed(() => this.store.primaryCurrency() && !this.combined() &&
    (!this.insights.data() || this.insights.loading()) && !this.insights.error());
  readonly hasUnconvertedBalance = computed(() => this.balances().some(row => row.currency !== this.store.primaryCurrency()));
  readonly rewardsCurrency = computed(() => this.combined()?.currency ?? this.balances().at(0)?.currency ?? 'USD');
  readonly showCardGuide = computed(() => this.store.isOwner() && this.store.profile().accounts.some(isCreditCard));
  readonly worthViews = computed(() => {
    const combined = this.combined();
    const balances = combined ? [combined] : this.balances();
    const history = this.insights.data()?.history;
    const range = this.range();
    const start = new Date();
    start.setDate(1);
    start.setMonth(start.getMonth() - range + 1);
    return balances.map(balance => {
      const all = combined?.history ?? history?.[balance.currency] ?? [];
      const points = range ? all.filter(point => point.date >= dateKey(start)) : all;
      const change = points.length > 1 ? points.at(-1)!.balance - points[0].balance : 0;
      return {balance, points, change, composition: this.composition(balance, !!combined)};
    });
  });
  readonly headline = computed(() => {
    if (this.waitingForRates()) return null;
    const views = this.worthViews();
    if (views.length === 1) return views[0];
    const balance = this.allAccountsTotal();
    return balance ? {balance, change: 0} : null;
  });
  private readonly today = dateKey();
  /** Card statements due in the next 30 days, merged into the recurring events by date. */
  readonly agenda = computed(() => {
    const limit = new Date();
    limit.setDate(limit.getDate() + 30);
    const statements = this.store.profile().accounts
      .filter(account => account.due && account.statement && account.due >= this.today && account.due <= dateKey(limit))
      .map(account => {
        const days = Math.round((Date.parse(account.due + 'T12:00:00') - Date.parse(this.today + 'T12:00:00')) / 86400000);
        return {key: 'statement/' + account.id, date: account.due!, name: account.name, statement: true,
          note: 'Statement due ' + (days ? days === 1 ? 'tomorrow' : 'in ' + days + ' days' : 'today'),
          amount: -account.statement!, currency: account.currency, displayValue: account.displayStatement
            ? {...account.displayStatement, amount: -account.displayStatement.amount} : null};
      });
    const events = (this.insights.data()?.events ?? []).map(event => ({key: event.id + event.date, date: event.date,
      name: event.name, statement: false, note: event.detected ? 'Estimated' : 'Scheduled', amount: event.amount, currency: event.currency, displayValue: event.displayValue}));
    return [...statements, ...events].sort((a, b) => a.date.localeCompare(b.date));
  });
  readonly accounts = computed(() => [...this.store.profile().accounts]
    .sort((a, b) => Number(this.owed(a)) - Number(this.owed(b)) || (b.balance ?? 0) - (a.balance ?? 0)).slice(0, 6));
  /** Assets and liabilities for the selected currency, split by account type. Combined totals have no per-account split. */
  private composition(row: Balance, combined: boolean) {
    const accounts = combined ? [] : this.store.profile().accounts
      .filter(account => account.balance !== null && (account.currency ?? 'USD') === row.currency);
    return [
      {label: 'Assets', total: row.cash, parts: this.parts(accounts.filter(account => !this.owed(account)), assetColors)},
      {label: 'Liabilities', total: row.cards, parts: this.parts(accounts.filter(account => this.owed(account)), liabilityColors)},
    ];
  }
  readonly recent = computed(() => this.store.profile().transactions.slice(0, 6));
  readonly context = computed(() => this.store.live ? (this.store.profile().updated
    ? 'Last import ' + this.store.profile().updated : 'Waiting for bank data') : 'Sample finance profile');

  constructor() {
    effect(() => {
      this.store.activeId();
      this.store.currencyDisplay();
      untracked(() => void this.insights.load());
    });
  }

  owed(account: Account): boolean { return account.kind === 'credit' || account.kind === 'loan'; }

  private parts(accounts: Account[], colors: string[]) {
    const sums = new Map<string, number>();
    for (const account of accounts) {
      const label = account.isCrypto ? 'Crypto' : account.kind === 'credit' && !isCreditCard(account) ? kindLabels.loan : kindLabels[account.kind];
      sums.set(label, (sums.get(label) ?? 0) + (account.balance ?? 0));
    }
    return [...sums].filter(([, amount]) => amount > 0).sort((a, b) => b[1] - a[1])
      .map(([label, amount], index) => ({label, amount, color: colors[Math.min(index, colors.length - 1)]}));
  }

  categoryName(id: string): string { return categoryLabel(this.store.profile().categories, id); }

  openTransaction(id: string): void {
    const row = this.recent().find(item => item.id === id);
    void this.router.navigate(['/transactions'], { queryParams: {selected: id, month: row?.date.slice(0, 7)} });
  }
}
