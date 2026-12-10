import { Component, inject, input, output, signal } from '@angular/core';
import { Icon } from './icon';
import type { BankStatus } from './live-api';
import { PreviewStore } from './preview-store';

@Component({
  selector: 'daymark-ibkr-setup',
  imports: [Icon],
  template: `
    <p class="secondary">Connect a read-only Flex report for daily brokerage balances and balance history.</p>
    <ol class="ibkr-steps">
      <li>Open <a href="https://www.interactivebrokers.com/sso/resolver?action=RM_FLEX_QUERIES"
        target="_blank" rel="noopener noreferrer">Flex Queries in Client Portal</a> under <b>Statements & Reporting</b>.</li>
      <li>Create an <b>Activity Flex Query</b>. Under <b>Net Asset Value (NAV) in Base</b>, select Account ID, Account Alias,
        Currency, Report Date, and Total.</li>
      <li>Under <b>Delivery Configuration → Add/Edit Account(s)</b>, select the accounts you want to sync.
        Choose <b>XML</b>, <b>Last Business Day</b>, and a year-month-day date format. Leave <b>Display Account Alias
        in Place of Account ID</b> off. Save the query and copy its ID.</li>
      <li>Enable <b>Flex Web Service</b> and copy the token. Use the master account if the setting is hidden.</li>
    </ol>
    <a class="button ibkr-help" href="https://www.interactivebrokers.com/docs/web-api/flex-web-service/client-portal-configuration"
      target="_blank" rel="noopener noreferrer"><svg lucideIcon="book-open"></svg>Official IBKR setup guide</a>
    <details class="ibkr-investment-setup">
      <summary>Add holdings and trades to the report</summary>
      <p>Edit the same <b>Activity Flex Query</b> in Client Portal and keep your existing NAV settings and account selection.</p>
      <ul>
        <li><b>Open Positions</b> · Choose <b>Summary</b>. Include Account ID, Currency, Symbol, Description, Conid,
          Quantity, Mark Price, Position Value, Cost Basis Money, FIFO Unrealized PNL, Side, and Level of Detail.</li>
        <li><b>Trades</b> · Choose <b>Executions</b> and <b>Closed Lots</b>. Include Account ID, Currency, Symbol,
          Description, Trade ID, Trade Date, Buy/Sell, Quantity, Trade Price, Net Cash, Realized PNL, Open Date Time,
          Holding Period Date Time, and Level of Detail. Closed lots tell Daymark when each sale’s shares were bought,
          which <b>Taxes</b> uses to tell long-term sales from short-term ones.</li>
      </ul>
      <p>Choose <b>Last 30 Calendar Days</b> for recent trade history. Save the report, then select <b>Sync now</b> under
        <b>Accounts → Connections</b>. Your existing Query ID and token still work.</p>
    </details>
    @if (store.live) {
      <form class="form-stack ibkr-form" autocomplete="off"
          (submit)="$event.preventDefault(); save(query.value, token.value)">
        <label>Flex Query ID <input #query type="text" inputmode="numeric" autocomplete="off" pattern="[0-9]+" maxlength="64" required></label>
        <label>Flex Web Service token <input #token type="password" inputmode="numeric" autocomplete="off"
          pattern="[0-9]+" maxlength="64" required></label>
        @if (target()?.status === 'reconnect') {
          <p class="secondary">Check the query settings or enter your current token to resume syncing.
          @if (target()?.errorCode === 'IBKR_ACCOUNT_SELECTION_CHANGED') {
            The report returned a new account. Review your IBKR account selection before updating the connection.
          }</p>
        }
        @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
        <div class="modal-actions">
          <button class="button" type="button" (click)="back.emit()" [disabled]="saving()">{{ target() ? 'Cancel' : 'Back' }}</button>
          <button class="button primary" type="submit" [disabled]="saving()">
            {{ saving() ? 'Saving…' : target() ? 'Update connection' : 'Connect Interactive Brokers' }}
          </button>
        </div>
      </form>
    } @else {
      <div class="modal-actions"><button class="button" type="button" (click)="back.emit()">Back</button></div>
    }
  `,
  styles: `
    .ibkr-steps { display: grid; gap: 9px; margin: 14px 0; padding-inline-start: 21px; color: var(--muted); line-height: 1.5; }
    .ibkr-steps li { padding-inline-start: 3px; }
    .ibkr-steps a { color: var(--teal); text-decoration: underline; text-underline-offset: 2px; }
    .ibkr-help { margin-block: 0 17px; }
    .ibkr-investment-setup { margin: 0 0 17px; color: var(--muted); line-height: 1.5; }
    .ibkr-investment-setup summary { color: var(--ink); cursor: pointer; font-weight: 600; }
    .ibkr-investment-setup p, .ibkr-investment-setup ul { margin-top: 8px; }
    .ibkr-form { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); align-items: start; }
    .ibkr-form > :not(label) { grid-column: 1 / -1; }
    @media (max-width: 520px) { .ibkr-form { grid-template-columns: 1fr; } }
  `,
})
export class IbkrSetup {
  readonly store = inject(PreviewStore);
  readonly target = input<BankStatus | null>(null);
  readonly back = output<void>();
  readonly connected = output<void>();
  readonly saving = signal(false);
  readonly error = signal('');
  private readonly profile = this.store.activeId();

  async save(query: string, token: string): Promise<void> {
    if (!this.store.isOwner() || this.profile !== this.store.activeId() || this.saving()) return;
    this.error.set('');
    this.saving.set(true);
    try {
      await this.store.api.profile(this.profile, 'PUT', '/connections/ibkr', { query: query.trim(), token: token.trim() });
      if (this.profile !== this.store.activeId()) return;
      await this.store.refresh();
      if (this.profile === this.store.activeId()) this.connected.emit();
    } catch (error) {
      this.error.set(error instanceof Error ? error.message : 'Unable to connect Interactive Brokers.');
    } finally {
      this.saving.set(false);
    }
  }
}
