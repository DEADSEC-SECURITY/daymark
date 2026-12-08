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
      <li>
        <strong>Choose your accounts</strong>
        <p>In IBKR, open <b>Statements & Reporting → Flex Queries</b>. Some portals call this menu <b>Performance & Reports</b>.
          If an account selector opens, check only the accounts you want in Daymark and choose <b>Save</b>.</p>
        <a class="text-action" href="https://www.interactivebrokers.com/sso/resolver?action=RM_FLEX_QUERIES" target="_blank" rel="noopener noreferrer">Open IBKR Client Portal <svg lucideIcon="arrow-right"></svg></a>
      </li>
      <li>
        <strong>Create an Activity Flex Query</strong>
        <p>Choose <b>Create</b> under <b>Activity Flex Query</b>. Name it Daymark. In <b>Net Asset Value (NAV) in Base</b>,
          select <b>Account ID, Account Alias, Currency, Report Date</b> and <b>Total</b>.</p>
        <p>Under <b>Delivery Configuration</b>, open <b>Add/Edit Account(s)</b> and select the accounts again. The report may
          default to one account even if the top menu shows several selected.</p>
        <p>Choose <b>XML</b> and <b>Last Business Day</b>. Use a year-month-day date format and leave
          <b>Display Account Alias in Place of Account ID</b> off. Save the query and copy its <b>Query ID</b> from the list.</p>
        <a class="text-action" href="https://www.ibkrguides.com/clientportal/performanceandstatements/activityflex.htm" target="_blank" rel="noopener noreferrer">IBKR’s illustrated query guide <svg lucideIcon="arrow-right"></svg></a>
      </li>
      <li>
        <strong>Get your Flex Web Service token</strong>
        <p>Open <b>Flex Web Service Configuration</b> and enable the service. If the panel is missing with multiple accounts
          selected, return to the master account to find it. Copy the token into Daymark below.</p>
        <a class="text-action" href="https://www.interactivebrokers.com/docs/web-api/flex-web-service/client-portal-configuration/enable-and-create-access-token" target="_blank" rel="noopener noreferrer">IBKR’s token guide <svg lucideIcon="arrow-right"></svg></a>
      </li>
    </ol>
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
        <div class="modal-actions ibkr-actions">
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
    .ibkr-steps { list-style: none; counter-reset: guide; margin: 18px 0 20px; padding: 0; }
    .ibkr-steps li { position: relative; counter-increment: guide; border-top: 1px solid var(--line); padding: 14px 0 14px 39px; }
    .ibkr-steps li:last-child { border-bottom: 1px solid var(--line); }
    .ibkr-steps li::before { content: counter(guide); position: absolute; top: 14px; left: 0; display: grid;
      place-items: center; width: 26px; height: 26px; border: 1px solid var(--line); border-radius: 50%; color: var(--muted); font-size: .8rem; }
    .ibkr-steps p { margin: 4px 0 7px; color: var(--muted); line-height: 1.5; }
    .ibkr-steps .text-action { width: fit-content; min-height: 32px; }
    .ibkr-form { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); align-items: start; }
    .ibkr-form > :not(label) { grid-column: 1 / -1; }
    .ibkr-actions { margin-top: 9px; }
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
