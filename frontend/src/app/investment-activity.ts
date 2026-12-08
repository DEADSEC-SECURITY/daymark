import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { dateLabel } from './finance';
import { PreviewStore } from './preview-store';
import { errorText, WorkflowResource } from './workflow-tools';

interface Instrument { id: string; symbol: string; description: string; currency: string; quantity: string; }
interface Holding extends Instrument {
  quote: string | null; marketValue: string; costBasis: string | null; unrealizedPnl: string | null;
}
interface Trade extends Instrument {
  side: 'BUY' | 'SELL'; date: string; price: string; netCash: string | null; realizedPnl: string | null;
}
interface Activity {
  holdingsDate: string | null; holdings: Holding[] | null;
  tradesThrough: string | null; trades: Trade[]; hasMoreTrades: boolean; reportIssue: string | null;
}

@Component({
  selector: 'daymark-investment-activity',
  template: `
    <section class="investment-activity" aria-label="Investment activity">
      <div class="investment-heading">
        <h3>Investment activity</h3>
        <div class="segments" role="group" aria-label="Investment activity view">
          <button type="button" [attr.aria-pressed]="view() === 'holdings'" (click)="view.set('holdings')">Holdings</button>
          <button type="button" [attr.aria-pressed]="view() === 'trades'" (click)="view.set('trades')">Trades</button>
        </div>
      </div>
      @if (activity.error()) {
        <p class="form-error" role="alert">{{ activity.error() }}
          <button type="button" class="text-action" (click)="activity.load()">Retry</button></p>
      } @else if (activity.data(); as data) {
        @if (data.reportIssue?.includes(view())) {
          <p class="form-error" role="status">The latest IBKR report is missing fields for this view.
            <button type="button" class="text-action" (click)="setup.emit()">Review setup</button></p>
        }
        @if (view() === 'holdings') {
          @if (data.holdingsDate) {
            <p class="secondary">IBKR closing prices · {{ date(data.holdingsDate, true) }}</p>
            <ul class="investment-list">
              @for (holding of data.holdings ?? []; track holding.id) {
                <li class="investment-row">
                  <span><strong>{{ holding.symbol }}</strong>@if (holding.description && holding.description !== holding.symbol) {
                    <small>{{ holding.description }}</small>
                  }<small>{{ holding.quantity }} units@if (holding.quote !== null) { · {{ price(holding.quote, holding.currency) }} each }</small></span>
                  <span><small>Market value</small><strong>{{ price(holding.marketValue, holding.currency) }}</strong>
                    @if (holding.costBasis !== null) { <small>Basis {{ price(holding.costBasis, holding.currency) }}</small> }</span>
                  <span><small>Unrealized P&L</small><strong [class.inflow]="positive(holding.unrealizedPnl)">{{ price(holding.unrealizedPnl, holding.currency, true) }}</strong></span>
                </li>
              } @empty { <li class="empty">No open positions on this statement.</li> }
            </ul>
          } @else {
            <p class="secondary investment-empty">Add <b>Open Positions</b> to the IBKR Flex Query and sync the connection.</p>
            <button type="button" class="button" (click)="setup.emit()">View IBKR setup</button>
          }
        } @else if (data.tradesThrough) {
          <p class="secondary">IBKR executions imported through {{ date(data.tradesThrough, true) }}</p>
          <ul class="investment-list">
            @for (trade of trades(); track trade.id) {
              <li class="investment-row">
                <span><strong>{{ trade.symbol }}</strong>@if (trade.description && trade.description !== trade.symbol) {
                  <small>{{ trade.description }}</small>
                }<small>{{ date(trade.date) }} · {{ trade.side === 'BUY' ? 'Buy' : 'Sell' }} · {{ trade.quantity }} units</small></span>
                <span><small>Fill price</small><strong>{{ price(trade.price, trade.currency) }}</strong>
                  @if (trade.netCash !== null) { <small>Net cash {{ price(trade.netCash, trade.currency, true) }}</small> }</span>
                <span><small>Realized P&L</small><strong [class.inflow]="positive(trade.realizedPnl)">{{ price(trade.realizedPnl, trade.currency, true) }}</strong></span>
              </li>
            } @empty { <li class="empty">No executions in the imported statements.</li> }
          </ul>
          @if (more()) { <button type="button" class="button" [disabled]="loadingMore()" (click)="loadMore()">Load older trades</button> }
          @if (pageError()) { <p class="form-error" role="alert">{{ pageError() }}</p> }
        } @else {
          <p class="secondary investment-empty">Add <b>Trades</b> to the IBKR Flex Query and sync the connection.</p>
          <button type="button" class="button" (click)="setup.emit()">View IBKR setup</button>
        }
      } @else {
        <p class="secondary" role="status">Loading investment activity…</p>
      }
    </section>
  `,
  styles: `
    :host { display: block; container-type: inline-size; }
    .investment-activity { display: grid; gap: 12px; margin: 18px 0; }
    .investment-heading { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; }
    .investment-heading h3 { margin: 0; }
    .investment-list { padding: 0; list-style: none; }
    .investment-row { display: grid; grid-template-columns: minmax(0, 1.25fr) repeat(2, minmax(0, 1fr)); gap: 12px;
      border-top: 1px solid var(--line); padding: 12px 0; font-variant-numeric: tabular-nums; }
    .investment-row span { display: grid; align-content: start; gap: 3px; overflow-wrap: anywhere; }
    .investment-row small { color: var(--muted); }
    .investment-activity > .button { justify-self: start; }
    @container (max-width: 420px) {
      .investment-row { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
      .investment-row span:first-child { grid-column: 1 / -1; }
    }
  `,
})
export class InvestmentActivity {
  readonly accountId = input.required<string>();
  readonly setup = output<void>();
  private readonly store = inject(PreviewStore);
  readonly activity = new WorkflowResource<Activity>(this.store, () => this.path());
  readonly view = signal<'holdings' | 'trades'>('holdings');
  readonly date = dateLabel;
  readonly extra = signal<{ source: Activity; trades: Trade[]; more: boolean; offset: number } | null>(null);
  readonly trades = computed(() => {
    const data = this.activity.data();
    const extra = this.extra();
    return [...(data?.trades ?? []), ...(extra && extra.source === data ? extra.trades : [])];
  });
  readonly more = computed(() => {
    const extra = this.extra();
    return extra && extra.source === this.activity.data() ? extra.more : this.activity.data()?.hasMoreTrades;
  });
  readonly loadingMore = signal(false);
  readonly pageError = signal('');

  constructor() {
    effect(() => {
      this.accountId();
      this.store.activeId();
      this.store.bankStatus().find(item => item.environment === 'ibkr')?.lastImportAt;
      untracked(() => void this.activity.load());
    });
  }

  positive(value: string | null): boolean { return value !== null && Number(value) > 0; }

  price(value: string | null, currency: string, signed = false): string {
    if (value === null) return '—';
    return new Intl.NumberFormat('en-US', { style: 'currency', currency, maximumFractionDigits: 6,
      signDisplay: signed ? 'exceptZero' : 'auto' }).format(Number(value));
  }

  async loadMore(): Promise<void> {
    const source = this.activity.data();
    if (!source || this.loadingMore() || !this.more()) return;
    this.pageError.set('');
    this.loadingMore.set(true);
    try {
      const previous = this.extra();
      const offset = previous?.source === source ? previous.offset : source.trades.length;
      const page = await this.store.api.profile<Activity>(this.store.activeId(), 'GET', this.path() + '?offset=' + offset);
      if (this.activity.data() === source) {
        const known = new Set(this.trades().map(trade => trade.id));
        this.extra.set({source, more: page.hasMoreTrades, offset: offset + page.trades.length, trades: [
          ...(previous?.source === source ? previous.trades : []), ...page.trades.filter(trade => !known.has(trade.id)),
        ]});
      }
    } catch (error) {
      if (this.activity.data() === source) this.pageError.set(errorText(error));
    } finally {
      this.loadingMore.set(false);
    }
  }

  private path(): string { return '/accounts/' + encodeURIComponent(this.accountId()) + '/investments'; }
}
