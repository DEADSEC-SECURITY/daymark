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
import { categoryLabel, dateLabel, money, totals, type Transaction } from './finance';
import { dateKey, dayLabel, WorkflowResource } from './workflow-tools';

interface Point { date: string; balance: number }
interface OverviewData { history: Record<string, Point[]>; events: RecurringEvent[];
  review: { count: number; rows: Omit<Transaction, 'icon'>[] } | null }

@Component({
  selector: 'daymark-overview',
  imports: [CardRewardsGuide, Icon, NetWorthChart, PageTitle, RouterLink, TransactionTable],
  template: `
    <daymark-page-title title="Overview" [context]="context()">
      @if (store.isOwner()) {
        <button type="button" class="button" (click)="shell.openConnection()"><svg lucideIcon="plus"></svg>Add account</button>
      }
    </daymark-page-title>
    @if (insights.error()) { <p class="form-error" role="alert">{{ insights.error() }} <button class="text-action" type="button" (click)="insights.load()">Retry</button></p> }
    <div class="overview-grid" [class.overview-with-card-guide]="showCardGuide()">
      <section class="panel overview-worth" aria-labelledby="worth-title">
        <header class="panel-heading">
          <h2 id="worth-title">Net worth</h2>
          @if (balances().length > 1) {
            <label class="workflow-field compact-field"><span class="sr-only">Net worth currency</span>
              <select [value]="selectedCurrency()" (change)="currency.set($any($event.target).value)">
                @for (row of balances(); track row.currency) { <option [value]="row.currency">{{ row.currency }}</option> }
              </select>
            </label>
          }
        </header>
        @if (balance(); as row) {
          <div class="overview-metrics">
            <div class="hero-metric metric">
              <strong>{{ money(row.netWorth, false, row.currency) }}</strong>
              @if (change(); as shift) { <span [class.inflow]="shift > 0">{{ money(shift, true, row.currency) }} over this period</span> }
            </div>
            <div class="metric"><span>Assets</span><strong>{{ money(row.cash, false, row.currency) }}</strong></div>
            <div class="metric"><span>Liabilities</span><strong>{{ money(row.cards, false, row.currency) }}</strong></div>
          </div>
          <div class="overview-range">
            <div class="segments" role="group" aria-label="Net worth history range">
              @for (option of ranges; track option.value) {
                <button type="button" [attr.aria-pressed]="range() === option.value" (click)="range.set(option.value)">{{ option.label }}</button>
              }
            </div>
          </div>
          @if (!store.live || points().length > 1) {
            <daymark-net-worth-chart [netWorth]="row.netWorth" [range]="range() || 12" [history]="store.live ? points() : null" [currency]="row.currency" />
          } @else {
            <div class="overview-history-empty">
              <p class="secondary">{{ insights.loading() ? 'Loading balance history…' : 'Balance history appears after two dates have synced across your accounts.' }}</p>
            </div>
          }
        } @else { <p class="empty">Balances will appear after the first bank sync.</p> }
      </section>
      @if (showCardGuide()) { <daymark-card-rewards-guide class="overview-card-guide" [currency]="selectedCurrency()" /> }
      <section class="panel overview-upcoming" aria-labelledby="upcoming-title">
        <header class="panel-heading"><h2 id="upcoming-title">Upcoming</h2><span class="secondary">Next 30 days</span></header>
        <ul class="workflow-list compact-ledger">
          @for (event of upcoming(); track event.id + event.date) {
            <li>
              <time [attr.datetime]="event.date">{{ day(event.date) }}</time>
              <span><strong>{{ event.name }}</strong><small>{{ event.detected ? 'Estimated' : 'Scheduled' }}</small></span>
              <span class="amount" [class.inflow]="event.amount > 0">{{ money(event.amount, true, event.currency) }}</span>
            </li>
          } @empty {
            <li class="empty">Confirmed bills and subscriptions appear here.</li>
          }
        </ul>
        <a class="text-action" routerLink="/recurring">View recurring <svg lucideIcon="arrow-right"></svg></a>
      </section>
      <section class="panel overview-transactions" aria-labelledby="recent-title">
        <header class="panel-heading"><h2 id="recent-title">Recent transactions</h2>
          <a class="text-action" routerLink="/transactions">View all <svg lucideIcon="arrow-right"></svg></a>
        </header>
        <daymark-transaction-table [profile]="store.profile()" [rows]="recent()" label="Recent transactions"
          [showPending]="false" (picked)="openTransaction($event)" />
      </section>
      @if (store.isOwner()) {
        <section class="panel overview-review" aria-labelledby="review-title">
          <header class="panel-heading"><h2 id="review-title">Needs review</h2>
            @if (insights.data()?.review; as review) { <span class="secondary">{{ review.count }} {{ review.count === 1 ? 'transaction' : 'transactions' }}</span> }
          </header>
          <ul class="workflow-list compact-ledger">
            @for (row of insights.data()?.review?.rows ?? []; track row.id) {
              <li><div><strong>{{ row.merchant }}</strong><small>{{ date(row.date) }} · {{ row.categoryId ? categoryName(row.categoryId) : 'Uncategorized' }}</small></div>
                <span class="amount">{{ money(row.amount, true, row.currency) }}</span></li>
            } @empty { <li class="empty">{{ insights.loading() ? 'Loading review inbox…' : 'No transactions waiting for review.' }}</li> }
          </ul>
          <a class="text-action" routerLink="/review">Open review inbox <svg lucideIcon="arrow-right"></svg></a>
        </section>
      }
    </div>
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
  readonly currency = signal('');
  readonly ranges = [{value: 1, label: '1M'}, {value: 6, label: '6M'}, {value: 12, label: '1Y'}, {value: 0, label: 'All'}];
  readonly balances = computed(() => {
    const accounts = this.store.profile().accounts.filter(account => account.balance !== null);
    const currencies = [...new Set(accounts.map(account => account.currency ?? 'USD'))];
    return currencies.map(currency => ({currency, ...totals(accounts.filter(account => (account.currency ?? 'USD') === currency))}));
  });
  readonly balance = computed(() => this.balances().find(row => row.currency === this.currency()) ?? this.balances()[0]);
  readonly selectedCurrency = computed(() => this.balance()?.currency ?? 'USD');
  readonly showCardGuide = computed(() => this.store.isOwner() && this.store.profile().accounts.some(isCreditCard));
  readonly points = computed(() => {
    const all = this.insights.data()?.history[this.selectedCurrency()] ?? [];
    const range = this.range();
    if (!range) return all;
    const start = new Date();
    start.setDate(1);
    start.setMonth(start.getMonth() - range + 1);
    return all.filter(point => point.date >= dateKey(start));
  });
  readonly change = computed(() => this.points().length > 1
    ? this.points().at(-1)!.balance - this.points()[0].balance : 0);
  readonly upcoming = computed(() => this.insights.data()?.events ?? []);
  readonly recent = computed(() => this.store.profile().transactions.slice(0, 6));
  readonly context = computed(() => this.store.live ? (this.store.profile().updated
    ? 'Last import ' + this.store.profile().updated : 'Waiting for bank data') : 'Sample finance profile');

  constructor() {
    effect(() => {
      this.store.activeId();
      this.currency.set('');
      untracked(() => void this.insights.load());
    });
  }

  categoryName(id: string): string { return categoryLabel(this.store.profile().categories, id); }

  openTransaction(id: string): void {
    const row = this.recent().find(item => item.id === id);
    void this.router.navigate(['/transactions'], { queryParams: {selected: id, month: row?.date.slice(0, 7)} });
  }
}
