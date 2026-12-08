import { toSignal } from '@angular/core/rxjs-interop';
import { NgTemplateOutlet } from '@angular/common';
import { Component, computed, effect, inject, signal, viewChild } from '@angular/core';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { BalanceHistory } from './balance-history';
import { CardRewardEditor } from './card-reward-editor';
import { isCreditCard } from './card-rewards';
import { Icon } from './icon';
import { InvestmentActivity } from './investment-activity';
import { accountIcon } from './fixtures';
import { dateLabel, money, type Account, type AccountSectionKind } from './finance';
import { ManualEntry } from './manual-account';
import { ManualHoldings } from './manual-holdings';
import { PreviewStore } from './preview-store';
import { Shell } from './shell';
import { Modal, PageTitle } from './ui';
import { viewportMatches } from './viewport';

const accountSections = [
  { kind: 'credit', title: 'Credit cards' },
  { kind: 'checking', title: 'Bank accounts' },
  { kind: 'savings', title: 'Savings' },
  { kind: 'investment', title: 'Investments' },
  { kind: 'crypto', title: 'Crypto' },
  { kind: 'loan', title: 'Loans & other credit' },
  { kind: 'other', title: 'Other accounts' },
] as const;

@Component({
  selector: 'daymark-accounts',
  imports: [BalanceHistory, CardRewardEditor, InvestmentActivity, ManualEntry, ManualHoldings, Modal, NgTemplateOutlet, PageTitle, RouterLink, Icon],
  template: `
    <daymark-page-title title="Accounts" [context]="context()">
      @if (store.isOwner()) {
        <div class="account-actions">
          <button class="button" type="button" (click)="shell.openConnection()"><svg lucideIcon="plus"></svg>Add account</button>
        </div>
      }
    </daymark-page-title>
    <div class="account-layout">
      <section class="panel account-picker">
        <h2>{{ store.isOwner() ? 'Your accounts' : 'Shared accounts' }}</h2>
        @for (section of sections(); track section.kind) {
          <section class="account-section" [attr.aria-labelledby]="'account-group-' + section.kind">
            <h3 [id]="'account-group-' + section.kind">{{ section.title }}</h3>
            <ul class="account-list">
              @for (account of section.accounts; track account.id) {
                <li><button type="button" class="account-row" [class.active]="account.id === selected()?.id"
                    [attr.aria-pressed]="account.id === selected()?.id" (click)="selection.set(account.id)">
                  <svg [lucideIcon]="accountIcon(section.kind)"></svg>
                  <span class="account-name"><strong>{{ account.name }}</strong>
                    <small>{{ account.institution }}@if (account.mask) { · ••{{ account.mask }} }</small>
                  </span>
                  <strong class="amount">{{ account.balance === null ? '—' : money(account.balance, false, account.currency) }}</strong>
                </button></li>
              }
            </ul>
          </section>
        } @empty { <p class="empty">No accounts yet.</p> }
      </section>
      @if (selected(); as account) {
        @if (phoneLayout()) {
          <daymark-modal [title]="account.name" [sheet]="true" (dismissed)="selection.set(null)">
            <ng-container [ngTemplateOutlet]="accountContent" />
          </daymark-modal>
        } @else {
          <section class="panel account-detail" aria-live="polite">
            <h2>{{ account.name }}</h2>
            <ng-container [ngTemplateOutlet]="accountContent" />
          </section>
        }
      }
    </div>
    <ng-template #accountContent>
      @if (selected(); as account) {
        <div class="panel-heading account-meta">
          <p class="secondary">{{ account.institution }} @if (isCreditCard(account)) { · Credit card } @if (account.mask) { · ••{{ account.mask }} }</p>
          @if (store.isOwner() && nameEdit()?.id !== account.id) {
            <button class="text-action" type="button" (click)="editName(account)"><svg lucideIcon="edit"></svg>Edit name</button>
          }
        </div>
        @if (store.isOwner() && nameEdit()?.id === account.id) {
          <form class="form-stack account-rename" data-defer-pwa-update (submit)="$event.preventDefault(); saveName(account.id, name.value)">
            <label for="account-nickname">Account name</label>
            <input id="account-nickname" #name type="text" maxlength="120" [value]="account.name" autocomplete="off">
            <div class="inline-actions">
              <button type="submit" class="button primary" [disabled]="nameSaving()">Save name</button>
              <button type="button" class="button" [disabled]="nameSaving()" (click)="nameEdit.set(null)">Cancel</button>
              @if (!account.isManual) {
                <button type="button" class="text-action" [disabled]="nameSaving()" (click)="saveName(account.id, null)">Use bank name</button>
              }
            </div>
            @if (nameError()) { <p class="form-error" role="alert">{{ nameError() }}</p> }
          </form>
        }
        <div class="account-facts">
          <div class="metric"><span>Current balance</span><strong>{{ account.balance === null ? 'Sync pending' : money(account.balance, false, account.currency) }}</strong></div>
          @if (account.kind === 'credit' && !store.live) {
            <div class="metric"><span>Statement balance</span><strong>{{ account.statement === undefined ? '—' : money(account.statement) }}</strong></div>
            <div class="metric"><span>Payment due</span><strong>{{ account.due ? dateLabel(account.due) : '—' }}</strong></div>
          }
        </div>
        @if (store.isOwner() && account.isManual) {
          @for (manual of [account]; track manual.id) {
            <daymark-manual-entry [account]="manual" (saved)="refreshBalanceHistory()" />
          }
        }
        @if (store.isOwner() && isCreditCard(account)) {
          @for (card of [account]; track card.id) { <daymark-card-reward-editor [account]="card" /> }
        }
        @if (account.isManual && account.hasInvestmentFeed && store.isOwner()) {
          @for (manual of [account]; track manual.id) {
            <daymark-manual-holdings [account]="manual" (changed)="refreshBalanceHistory()" />
          }
        }
        @if (!account.isManual && account.hasInvestmentFeed && store.isOwner()) {
          @for (brokerage of [account]; track brokerage.id) {
            <daymark-investment-activity [accountId]="brokerage.id" (setup)="openInvestmentSetup()" />
          }
        } @else {
        <h3>{{ isCreditCard(account) ? 'Recent card activity' : 'Recent activity' }}</h3>
        @if (activity().length) {
          <ul class="account-activity">
            @for (row of activity(); track row.id) {
              <li><svg [lucideIcon]="row.icon"></svg><strong>{{ row.merchant }}</strong>
                <span class="secondary">{{ dateLabel(row.date) }}</span>
                <span class="amount" [class.inflow]="row.amount > 0">{{ money(row.amount, true, row.currency) }}</span>
              </li>
            }
          </ul>
        } @else {
          <p class="empty">{{ account.balance === null ? 'Awaiting the first sync.' : 'No transactions yet.' }}</p>
        }
        @if (activity().length || account.isManual) {
          <a class="text-action" routerLink="/transactions" [queryParams]="{account: account.id}">View transactions <svg lucideIcon="arrow-right"></svg></a>
        }
        }
        @if (store.live) { <daymark-balance-history [accountId]="account.id" /> }
      }
    </ng-template>
    @if (store.live && store.bankStatus().length) {
      <section class="panel settings-panel">
        <header class="panel-heading"><h2>Connections</h2>
          <div class="account-actions">
            @if (store.isOwner()) { <button type="button" class="button" (click)="sync()" [disabled]="syncing()">Sync now</button> }
            <button type="button" class="button" (click)="store.refresh()">Refresh status</button>
          </div>
        </header>
        <ul class="rule-list">
          @for (item of store.bankStatus(); track item.id) {
            <li><div class="panel-heading"><strong>{{ item.institution }}</strong>
              @if (item.environment === 'ibkr' && store.isOwner()) {
                <button type="button" class="button" (click)="shell.openConnection(item)">Update connection</button>
              } @else if (item.status === 'reconnect' && store.isOwner() && item.environment === store.api.session()?.plaidEnvironment) {
                <button type="button" class="button" [attr.aria-label]="'Reconnect ' + item.institution" (click)="shell.openConnection(item)">Reconnect</button>
              }
              </div><p class="secondary">{{ item.status === 'ready' ? 'Synced' : item.status === 'reconnect' ? 'Reconnect required' : item.status === 'retry' ? 'Sync will retry' : 'Sync queued' }}</p>
              <p class="secondary">Last import {{ item.lastImportAt ? timestamp(item.lastImportAt) : 'pending' }} · {{ item.environment === 'ibkr' ? 'Statement date' : 'Bank updated' }}
                {{ item.sourceUpdatedAt ? (item.environment === 'ibkr' ? dateLabel(item.sourceUpdatedAt.slice(0, 10)) : timestamp(item.sourceUpdatedAt)) : 'unavailable' }}</p></li>
          }
        </ul>
        @if (note()) { <p class="secondary" role="status">{{ note() }}</p> }
      </section>
    }
  `,
})
export default class Accounts {
  readonly store = inject(PreviewStore);
  readonly shell = inject(Shell);
  readonly money = money;
  readonly dateLabel = dateLabel;
  readonly accountIcon = accountIcon;
  readonly isCreditCard = isCreditCard;
  private readonly route = inject(ActivatedRoute);
  private readonly selectionQuery = toSignal(this.route.queryParamMap, { initialValue: this.route.snapshot.queryParamMap });
  readonly selection = signal<string | null>(null);
  private readonly balanceHistory = viewChild(BalanceHistory);
  readonly phoneLayout = viewportMatches('(max-width: 640px)');
  readonly sections = computed(() => {
    const accountsByKind = new Map<AccountSectionKind, Account[]>();
    for (const account of this.store.profile().accounts) {
      let kind: AccountSectionKind = account.kind;
      if (account.isCrypto) kind = 'crypto';
      else if (kind === 'credit' && !isCreditCard(account)) kind = 'loan';
      const accounts = accountsByKind.get(kind) ?? [];
      accounts.push(account);
      accountsByKind.set(kind, accounts);
    }
    return accountSections.flatMap(section => {
      const accounts = accountsByKind.get(section.kind);
      return accounts ? [{ ...section, accounts }] : [];
    });
  });
  readonly selected = computed(() => {
    const entries = this.store.profile().accounts;
    const selected = entries.find((account) => account.id === this.selection());
    return selected ?? (this.phoneLayout() ? null : this.sections()[0]?.accounts[0] ?? null);
  });
  readonly activity = computed(() => this.store.profile().transactions.filter((row) => row.accountId === this.selected()?.id).slice(0, 3));
  readonly syncing = signal(false);
  readonly nameEdit = signal<{id: string} | null>(null);
  readonly nameSaving = signal(false);
  readonly nameError = signal('');
  readonly note = signal('');
  readonly context = computed(() => (this.store.isOwner() ? '' : 'Shared · View only · ') +
    (this.store.live ? (this.store.profile().updated ? 'Last import ' + this.store.profile().updated :
      this.store.bankStatus().length ? 'Waiting for account data' : '') :
      'Updated today at ' + this.store.profile().updated));

  constructor() {
    effect(() => {
      const id = this.selectionQuery().get('selected');
      this.selection.set(id);
    });
  }

  timestamp(value: string): string { return new Date(value).toLocaleString(); }

  openInvestmentSetup(): void {
    const connection = this.store.bankStatus().find(item => item.environment === 'ibkr');
    if (!connection) return;
    if (this.phoneLayout()) this.selection.set(null);
    this.shell.openConnection(connection);
  }

  refreshBalanceHistory(): void {
    const history = this.balanceHistory();
    if (history?.result()) void history.load();
  }

  editName(account: Account): void {
    this.nameError.set('');
    this.nameEdit.set({ id: account.id });
  }

  async saveName(id: string, value: string | null): Promise<void> {
    if (this.nameSaving()) return;
    if (value !== null && !value.trim()) {
      this.nameError.set('Enter an account name.');
      return;
    }
    this.nameSaving.set(true);
    this.nameError.set('');
    try {
      await this.store.renameAccount(id, value?.trim() ?? null);
      if (this.nameEdit()?.id === id) this.nameEdit.set(null);
    } catch (error) {
      if (this.nameEdit()?.id === id) this.nameError.set(error instanceof Error ? error.message : 'Unable to save the account name.');
    } finally {
      this.nameSaving.set(false);
    }
  }

  async sync(): Promise<void> {
    this.syncing.set(true);
    try { await this.store.startSync(); this.note.set('Sync requested.'); }
    catch (error) { this.note.set(error instanceof Error ? error.message : 'Unable to start sync.'); }
    finally { this.syncing.set(false); }
  }
}
