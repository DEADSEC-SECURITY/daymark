import { Component, computed, inject, input, signal } from '@angular/core';
import { dateLabel, money } from './finance';
import { PreviewStore } from './preview-store';

interface Balance { date: string; balance: number; currency: string; source: string }
interface History { rows: Balance[]; nextBefore: string | null }

@Component({
  selector: 'daymark-balance-history',
  template: `
    <section class="import-section">
      <h3>Balance history</h3>
      @if (result(); as page) {
        @if (page.rows.length) {
          <ul class="rule-list">
            @for (row of page.rows; track row.date) {
              <li class="panel-heading">
                <span>{{ dateLabel(row.date, true) }} <small class="secondary">{{ row.source === 'monarch' ? '· Monarch import' : '' }}</small></span>
                <strong class="amount">{{ money(row.balance, false, row.currency) }}</strong>
              </li>
            }
          </ul>
        } @else { <p class="secondary">No balance history for this account.</p> }
        <div class="panel-heading">
          @if (page.nextBefore) {
            <button type="button" class="button" [disabled]="busy()" (click)="load(page.nextBefore)">Load older balances</button>
          }
          <button type="button" class="text-action" [disabled]="busy()" (click)="current.set(null)">Close balance history</button>
        </div>
      } @else {
        <button type="button" class="button" [disabled]="busy()" (click)="load()">View balance history</button>
      }
      @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
    </section>
  `,
})
export class BalanceHistory {
  private readonly store = inject(PreviewStore);
  readonly accountId = input.required<string>();
  readonly revision = input.required<number>();
  readonly current = signal<{ key: string; result: History } | null>(null);
  private readonly key = computed(() => [this.store.activeId(), this.accountId(), this.revision()].join('/'));
  readonly result = computed(() => {
    const current = this.current();
    return current?.key === this.key() ? current.result : null;
  });
  readonly busy = signal(false);
  readonly error = signal('');
  readonly dateLabel = dateLabel;
  readonly money = money;

  async load(before: string | null = null): Promise<void> {
    const key = this.key();
    this.busy.set(true);
    this.error.set('');
    try {
      const previous = before ? this.result()?.rows ?? [] : [];
      const path = '/accounts/' + encodeURIComponent(this.accountId()) + '/balance-history'
        + (before ? '?before=' + encodeURIComponent(before) : '');
      const page = await this.store.api.profile<History>(this.store.activeId(), 'GET', path);
      if (key === this.key()) this.current.set({ key, result: { rows: [...previous, ...page.rows], nextBefore: page.nextBefore } });
    } catch (error) {
      if (key === this.key()) this.error.set(error instanceof Error ? error.message : 'Unable to read balance history.');
    } finally {
      this.busy.set(false);
    }
  }
}
