import { Component, effect, inject, signal, untracked } from '@angular/core';
import { money, type Transaction } from './finance';
import { FormSelect } from './form-select';
import { PreviewStore } from './preview-store';
import { Modal } from './ui';
import { dayLabel, errorText, WorkflowResource } from './workflow-tools';

interface AccountShare {id: string; account: string; userId: string; name: string}
interface SharedAccount {id: string; name: string; owner: string; balance: number | null; currency: string}
type ReceiptRow = Pick<Transaction, 'id' | 'date' | 'merchant' | 'amount' | 'pending'> & {currency: string};
interface SharedHistory {rows: ReceiptRow[]; nextAfter: string | null}

@Component({
  selector: 'daymark-account-sharing',
  imports: [FormSelect, Modal],
  template: `
    <div class="sharing-layout" style="margin-block-start: var(--panel-gap)">
      <section class="panel share-card" aria-labelledby="outgoing-accounts">
        <header>
          <h2 id="outgoing-accounts">Individual accounts</h2>
          <p class="secondary">Give someone access to the balance and transactions for one account.</p>
        </header>
        @if (outgoing.error()) { <p class="form-error" role="alert">{{ outgoing.error() }}</p> }
        @if (outgoing.status()) { <p class="status-note" role="status">{{ outgoing.status() }}</p> }
        <ul class="share-list">
          @for (grant of outgoing.data() ?? []; track grant.id + grant.userId) {
            <li><span class="account-name"><strong>{{ grant.account }}</strong><small>{{ grant.name }}</small></span>
              <button class="text-action danger-action" type="button" [disabled]="outgoing.saving()"
                (click)="remove(grant)">Remove access<span class="sr-only"> for {{ grant.name }}</span></button></li>
          } @empty { <li class="empty">No individual accounts shared.</li> }
        </ul>
        <button class="button" type="button" [disabled]="!store.profile().accounts.length"
          (click)="grantOpen.set(true)">Share an account</button>
      </section>
      <section class="panel share-card" aria-labelledby="incoming-accounts">
        <header><h2 id="incoming-accounts">Accounts shared with you</h2></header>
        @if (incoming.error()) { <p class="form-error" role="alert">{{ incoming.error() }}</p> }
        <ul class="share-list">
          @for (account of incoming.data() ?? []; track account.id) {
            <li><span class="account-name"><strong>{{ account.name }}</strong><small>{{ account.owner }}</small></span>
              @if (account.balance !== null) { <span class="amount">{{ money(account.balance, account.currency) }}</span> }
              <button class="button" type="button" (click)="open(account)">View<span class="sr-only"> {{ account.name }}</span></button>
            </li>
          } @empty { <li class="empty">No individual accounts have been shared with you.</li> }
        </ul>
      </section>
    </div>
    @if (grantOpen()) {
      <daymark-modal title="Share an account" (dismissed)="!outgoing.saving() && grantOpen.set(false)">
        <form class="form-stack" (submit)="$event.preventDefault(); grant(account.value, email.value)">
          <label class="workflow-field">Account
            <daymark-select><select #account>
              @for (row of store.profile().accounts; track row.id) { <option [value]="row.id">{{ row.name }} · {{ row.institution }}</option> }
            </select></daymark-select>
          </label>
          <label class="workflow-field">Verified Daymark email <input #email type="email" required maxlength="320"></label>
          @if (outgoing.error()) { <p class="form-error" role="alert">{{ outgoing.error() }}</p> }
          <div class="modal-actions">
            <button class="button" type="button" [disabled]="outgoing.saving()" (click)="grantOpen.set(false)">Cancel</button>
            <button class="button primary" type="submit" [disabled]="outgoing.saving()">Grant view access</button>
          </div>
        </form>
      </daymark-modal>
    }
    @if (selected(); as account) {
      <daymark-modal [title]="account.name" [context]="account.owner + ' · View only'" [wide]="true" (dismissed)="selected.set(null)">
        @if (historyError()) { <p class="form-error" role="alert">{{ historyError() }}</p> }
        <ul class="recurring-series">
          @for (row of history().rows; track row.id) {
            <li><span class="account-name"><strong>{{ row.merchant }}</strong>
              <small>{{ date(row.date) }}@if (row.pending) { · Pending }</small></span>
              <span class="amount">{{ money(row.amount, row.currency) }}</span></li>
          } @empty {
            @if (!historyError()) { <li class="empty">{{ loading() ? 'Loading transactions…' : 'No transactions yet.' }}</li> }
          }
        </ul>
        @if (history().nextAfter) {
          <button class="button" type="button" [disabled]="loading()" (click)="loadHistory(account, history().nextAfter)">Show older transactions</button>
        }
      </daymark-modal>
    }
  `,
})
export class AccountSharing {
  readonly store = inject(PreviewStore);
  readonly outgoing = new WorkflowResource<AccountShare[]>(this.store, () => '/account-shares');
  readonly incoming = new WorkflowResource<SharedAccount[]>(this.store, () => '/shared-accounts');
  readonly grantOpen = signal(false);
  readonly selected = signal<SharedAccount | null>(null);
  readonly history = signal<SharedHistory>({rows: [], nextAfter: null});
  readonly historyError = signal('');
  readonly loading = signal(false);
  readonly date = dayLabel;
  private request = 0;

  constructor() {
    effect(() => {
      this.store.activeId();
      if (!this.store.isOwner()) return;
      untracked(() => {
        this.selected.set(null);
        this.grantOpen.set(false);
        void this.outgoing.load();
        void this.incoming.load();
      });
    });
  }

  money(amount: number, code: string): string { return money(amount, false, code); }

  async grant(id: string, email: string): Promise<void> {
    if (await this.outgoing.save('POST', '/account-shares', {account_id: id, email: email.trim()}, 'Account shared.')) {
      this.grantOpen.set(false);
    }
  }

  remove(grant: AccountShare): void {
    void this.outgoing.save('DELETE', '/account-shares/' + grant.id + '/' + grant.userId, undefined, 'Account sharing removed.');
  }

  open(account: SharedAccount): void {
    this.history.set({rows: [], nextAfter: null});
    this.selected.set(account);
    void this.loadHistory(account, null);
  }

  async loadHistory(account: SharedAccount, after: string | null): Promise<void> {
    const profile = this.store.activeId();
    const request = ++this.request;
    this.loading.set(true);
    this.historyError.set('');
    try {
      const path = '/shared-accounts/' + account.id + '/transactions' + (after ? '?after=' + encodeURIComponent(after) : '');
      const result = await this.store.api.profile<SharedHistory>(profile, 'GET', path);
      if (request !== this.request || this.selected()?.id !== account.id || profile !== this.store.activeId()) return;
      this.history.set(after ? {rows: [...this.history().rows, ...result.rows], nextAfter: result.nextAfter} : result);
    } catch (error) {
      if (request === this.request) {
        this.history.set({rows: [], nextAfter: null});
        this.historyError.set(errorText(error));
      }
    } finally {
      if (request === this.request) this.loading.set(false);
    }
  }
}
