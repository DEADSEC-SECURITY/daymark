import { Component, computed, inject, signal } from '@angular/core';
import { Router, RouterLink } from '@angular/router';
import { Icon } from './icon';
import { money, totals } from './finance';
import { NetWorthChart } from './net-worth-chart';
import { PreviewStore } from './preview-store';
import { Shell } from './shell';
import { TransactionTable } from './transaction-table';
import { PageTitle } from './ui';

@Component({
  selector: 'daymark-overview',
  imports: [PageTitle, NetWorthChart, TransactionTable, Icon, RouterLink],
  template: `
    <daymark-page-title title="Overview" [context]="context()">
      @if (store.isOwner()) {
        <button type="button" class="button" (click)="shell.openConnection()"><svg lucideIcon="plus"></svg>Add account</button>
      }
    </daymark-page-title>
    @if (store.live) {
      <section class="panel settings-panel" aria-label="Current balances">
        <h2>Current balances</h2>
        @for (summary of byCurrency(); track summary.currency) {
          <div class="worth-head">
            <div class="metric hero-metric"><span>Net balance · {{ summary.currency }}</span><strong>{{ money(summary.netWorth, false, summary.currency) }}</strong></div>
            <div class="metric"><span>Assets</span><strong>{{ money(summary.cash, false, summary.currency) }}</strong></div>
            <div class="metric"><span>Liabilities</span><strong>{{ money(summary.cards, false, summary.currency) }}</strong></div>
          </div>
        } @empty { <p class="empty">Balances will appear after the first bank sync.</p> }
      </section>
    } @else {
    <section class="panel worth-panel" aria-label="Net worth and balances">
      <div class="worth-head">
        <div class="metric hero-metric"><span>Net worth</span><strong>{{ money(summary().netWorth) }}</strong></div>
        <div class="metric"><span>Cash</span><strong>{{ money(summary().cash) }}</strong></div>
        <div class="metric"><span>Card balances</span><strong>{{ money(summary().cards) }}</strong></div>
        <label class="select-wrap chart-range">
          <span class="sr-only">Net worth history range</span>
          <select [value]="range()" (change)="setRange($event)">
            <option value="6">6 months</option><option value="3">3 months</option><option value="1">1 month</option>
          </select>
          <svg lucideIcon="chevron-down"></svg>
        </label>
      </div>
      <daymark-net-worth-chart [netWorth]="summary().netWorth" [range]="range()" />
    </section>
    }
    <section class="panel recent-panel">
      <header class="panel-heading"><h2>Recent transactions</h2>
        <a class="text-action" routerLink="/transactions">View all <svg lucideIcon="arrow-right"></svg></a>
      </header>
      <daymark-transaction-table [profile]="store.profile()" [rows]="recent()" label="Recent transactions"
        [showPending]="false" (picked)="openTransaction($event)" />
    </section>
  `,
})
export default class Overview {
  readonly store = inject(PreviewStore);
  readonly shell = inject(Shell);
  private readonly router = inject(Router);
  readonly money = money;
  readonly range = signal(6);
  readonly summary = computed(() => totals(this.store.profile().accounts));
  readonly byCurrency = computed(() => {
    const accounts = this.store.profile().accounts.filter((account) => account.balance !== null);
    const currencies = [...new Set(accounts.map((account) => account.currency ?? 'USD'))];
    return currencies.map((currency) => ({ currency, ...totals(accounts.filter((account) => (account.currency ?? 'USD') === currency)) }));
  });
  readonly recent = computed(() => this.store.profile().transactions.slice(0, 3));
  readonly context = computed(() => (this.store.isOwner() ? '' : 'Shared · View only · ') +
    (this.store.live ? (this.store.profile().updated ? 'Last import ' + this.store.profile().updated : 'Waiting for bank data') :
      'Updated today at ' + this.store.profile().updated));

  setRange(event: Event): void {
    this.range.set(Number((event.target as HTMLSelectElement).value));
  }

  openTransaction(id: string): void {
    void this.router.navigate(['/transactions'], { queryParams: { selected: id } });
  }
}
