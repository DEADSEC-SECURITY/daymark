import { toSignal } from '@angular/core/rxjs-interop';
import { NgTemplateOutlet } from '@angular/common';
import { Component, computed, effect, inject, signal, viewChild } from '@angular/core';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { BalanceHistory } from './balance-history';
import { CardRewardEditor } from './card-reward-editor';
import { isCreditCard } from './card-rewards';
import { Icon } from './icon';
import { InvestmentActivity } from './investment-activity';
import type { BankStatus } from './live-api';
import { accountIcon } from './fixtures';
import { dateLabel, money, totals, type Account, type AccountSectionKind, type Transaction } from './finance';
import { ManualAmountEditor, ManualEntry } from './manual-account';
import { ManualHoldings } from './manual-holdings';
import { PreviewStore } from './preview-store';
import { Shell } from './shell';
import { Modal, PageTitle } from './ui';
import { workspaceWithin } from './viewport';
import { dateKey } from './workflow-tools';
import { VehicleAccount } from './vehicle-account';

const accountSections = [
  { kind: 'checking', title: 'Bank accounts' },
  { kind: 'savings', title: 'Savings' },
  { kind: 'investment', title: 'Investments' },
  { kind: 'crypto', title: 'Crypto' },
  { kind: 'car', title: 'Vehicles' },
  { kind: 'other', title: 'Other accounts' },
  { kind: 'credit', title: 'Credit cards' },
  { kind: 'loan', title: 'Loans & other credit' },
] as const;

@Component({
  selector: 'daymark-accounts',
  imports: [BalanceHistory, CardRewardEditor, InvestmentActivity, ManualAmountEditor, ManualEntry, ManualHoldings, Modal, NgTemplateOutlet, PageTitle, RouterLink, Icon, VehicleAccount],
  template: `
    <daymark-page-title title="Accounts" [context]="context()">
      @if (store.isOwner()) {
        <div class="account-actions">
          <button class="button primary" type="button" (click)="shell.openConnection()"><svg lucideIcon="plus"></svg>Add account</button>
        </div>
      }
    </daymark-page-title>
    @if (bankConnectionNotice(); as message) { <p class="status-note" role="status">{{ message }}</p> }
    <div class="account-layout">
      <div class="account-side">
        <section class="panel account-picker">
          <header class="account-picker-head">
            <h2>{{ store.isOwner() ? 'Your accounts' : 'Shared accounts' }}</h2>
            @for (row of summary(); track row.currency) {
              <p class="secondary">@if (summary().length > 1) { {{ row.currency }} · }Assets <strong>{{ money(row.cash, false, row.currency) }}</strong>
                · Owed <strong>{{ money(row.cards, false, row.currency) }}</strong></p>
            }
          </header>
          @if (archivedCount()) {
            <button class="text-action" type="button" (click)="showArchived.set(!showArchived())">
              {{ showArchived() ? 'Hide archived accounts' : 'Show archived accounts (' + archivedCount() + ')' }}
            </button>
          }
          @for (section of sections(); track section.kind) {
            <section class="account-section" [attr.aria-labelledby]="'account-group-' + section.kind">
              <h3 [id]="'account-group-' + section.kind">{{ section.title }}</h3>
              <ul class="account-list">
                @for (account of section.accounts; track account.id) {
                  <li><button type="button" class="account-row" [class.active]="account.id === selected()?.id"
                      [attr.aria-pressed]="account.id === selected()?.id" (click)="selection.set(account.id)">
                    <span class="account-symbol"><svg [lucideIcon]="accountIcon(section.kind)"></svg></span>
                    <span class="account-name"><strong>{{ account.name }}</strong>
                      <small>{{ account.institution }}@if (account.mask) { · ••{{ account.mask }} }@if (account.archived) { · Archived }@if (owed(account)) { · owed }</small>
                    </span>
                    <strong class="amount">{{ account.balance === null ? '—' : store.displayMoney(account.balance, account.currency, account.displayValue) }}</strong>
                  </button></li>
                }
              </ul>
            </section>
          } @empty { <p class="empty">No accounts yet.</p> }
        </section>
        @if (store.live && store.bankStatus().length) {
          <section class="panel account-connections" aria-labelledby="connections-title">
            <header class="panel-heading"><h2 id="connections-title">Connections</h2>
              <div class="account-actions">
                @if (store.isOwner()) { <button type="button" class="button" (click)="sync()" [disabled]="syncing()">Sync now</button> }
                <button type="button" class="text-action" (click)="store.refresh()">Refresh status</button>
              </div>
            </header>
            <ul class="connection-list">
              @for (item of store.bankStatus(); track item.id) {
                <li>
                  <div class="connection-head"><strong>{{ item.institution }}</strong>
                    <span class="pill" [class.done]="item.status === 'ready'" [class.notice]="item.status === 'reconnect'">{{
                      item.status === 'ready' ? 'Synced' : item.status === 'reconnect' ? 'Reconnect required' : item.status === 'retry' ? 'Sync will retry' : item.status === 'disconnected' ? 'Disconnected' : item.status === 'retired' ? 'Provider retired' : 'Sync queued' }}</span>
                  </div>
                  <p class="secondary">{{ providerLabel(item.environment) }} · Last import {{ item.lastImportAt ? timestamp(item.lastImportAt) : 'pending' }}
                    @if (item.sourceUpdatedAt) {
                      · {{ item.environment === 'ibkr' ? 'Statement date' : 'Bank updated' }}
                      {{ item.environment === 'ibkr' ? dateLabel(item.sourceUpdatedAt.slice(0, 10)) : timestamp(item.sourceUpdatedAt) }}
                    }
                    @if (item.consentExpiresAt && item.status !== 'disconnected') {
                      · Consent through {{ dateLabel(item.consentExpiresAt.slice(0, 10)) }}
                    }
                  </p>
                  @if (item.environment === 'ibkr' && store.isOwner()) {
                    <button type="button" class="button" (click)="shell.openConnection(item)">Update connection</button>
                  } @else if (store.isOwner() && item.status !== 'disconnected' && (item.environment === 'enablebank' || item.status === 'reconnect')) {
                    <button type="button" class="button" [attr.aria-label]="'Reconnect ' + item.institution" (click)="shell.openConnection(item)">
                      {{ item.status === 'reconnect' ? 'Reconnect' : 'Renew consent' }}
                    </button>
                  }
                  @if (store.isOwner() && item.status !== 'disconnected') {
                    <button type="button" class="text-action danger-action" (click)="disconnecting.set(item)">Disconnect</button>
                  }
                </li>
              }
            </ul>
            @if (note()) { <p class="secondary" role="status">{{ note() }}</p> }
          </section>
        }
      </div>
      @if (selected(); as account) {
        @if (phoneLayout()) {
          <daymark-modal [title]="account.name" [sheet]="true" (dismissed)="selection.set(null)">
            <div class="panel-heading account-meta">
              <ng-container [ngTemplateOutlet]="accountMeta" /><ng-container [ngTemplateOutlet]="renameAction" />
            </div>
            <ng-container [ngTemplateOutlet]="accountContent" />
          </daymark-modal>
        } @else {
          <section class="panel account-detail" aria-live="polite">
            <header class="account-head">
              <span class="account-symbol large"><svg [lucideIcon]="accountIcon(sectionKind(account))"></svg></span>
              <div class="account-name"><h2>{{ account.name }}</h2><ng-container [ngTemplateOutlet]="accountMeta" /></div>
              <ng-container [ngTemplateOutlet]="renameAction" />
            </header>
            <ng-container [ngTemplateOutlet]="accountContent" />
          </section>
        }
      }
    </div>
    @if (disconnecting(); as item) {
      <daymark-modal title="Disconnect connection" [context]="item.institution" (dismissed)="!lifecycleBusy() && cancelDisconnect()">
        <p>Daymark will stop syncing this connection and retain its existing accounts and transactions.</p>
        @if (lifecycleError()) { <p class="form-error" role="alert">{{ lifecycleError() }}</p> }
        <div class="modal-actions">
          <button type="button" class="button" [disabled]="lifecycleBusy()" (click)="cancelDisconnect()">Cancel</button>
          <button type="button" class="button danger" [disabled]="lifecycleBusy()" (click)="disconnect(item)">Disconnect</button>
        </div>
      </daymark-modal>
    }
    <ng-template #accountMeta>
      @if (selected(); as account) {
        <p class="secondary">{{ account.institution }} @if (isCreditCard(account)) { · Credit card } @if (account.mask) { · ••{{ account.mask }} }</p>
      }
    </ng-template>
    <ng-template #renameAction>
      @if (selected(); as account) {
        @if (store.isOwner() && nameEdit()?.id !== account.id) {
          <button class="button" type="button" (click)="editName(account)"><svg lucideIcon="edit"></svg>Edit name</button>
        }
      }
    </ng-template>
    <ng-template #accountContent>
      @if (selected(); as account) {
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
        <dl class="account-facts">
          <div class="account-fact"><dt>Current balance</dt>
            <dd>{{ account.balance === null ? 'Sync pending' : store.displayMoney(account.balance, account.currency, account.displayValue) }}</dd>
            @if (owed(account) && account.balance !== null) { <dd class="fact-note">Owed on this account</dd> }
          </div>
          @if (account.kind === 'credit' && !store.live) {
            @let due = dueNote(account);
            <div class="account-fact"><dt>Statement balance</dt><dd>{{ account.statement === undefined ? '—' : store.displayMoney(account.statement, account.currency, account.displayStatement) }}</dd></div>
            <div class="account-fact" [class.notice]="!!due"><dt>Payment due</dt><dd>{{ account.due ? dateLabel(account.due) : '—' }}</dd>
              @if (due) { <dd class="fact-note">{{ due }}</dd> }
            </div>
          }
        </dl>
        @if (store.live && store.isOwner()) {
          <div class="inline-actions">
            <button type="button" class="text-action" [disabled]="lifecycleBusy()" (click)="archive(account)">
              {{ account.archived ? 'Restore account' : 'Archive account' }}
            </button>
            <small class="secondary">Archiving hides the account from the main list and keeps its history and balance.</small>
          </div>
          @if (!disconnecting() && lifecycleError()) { <p class="form-error" role="alert">{{ lifecycleError() }}</p> }
        }
        @if (account.kind === 'car') {
          @for (car of [account]; track car.id) {
            <daymark-vehicle-account [account]="car" (changed)="refreshBalances()" />
          }
        } @else if (store.isOwner() && account.isManual) {
          @for (manual of [account]; track manual.id) {
            <daymark-manual-entry [account]="manual" (saved)="refreshBalanceHistory()" />
          }
        }
        @if (account.isManual && (account.hasInvestmentFeed || account.isCrypto) && store.isOwner()) {
          @for (manual of [account]; track manual.id) {
            <daymark-manual-holdings [account]="manual" (changed)="refreshBalanceHistory()" />
          }
        }
        @if (account.kind !== 'car') { <div class="account-columns">
          <div class="account-column">
            @if (!account.isManual && account.hasInvestmentFeed && store.isOwner()) {
              @for (brokerage of [account]; track brokerage.id) {
                <daymark-investment-activity [accountId]="brokerage.id" (setup)="openInvestmentSetup()" />
              }
            } @else {
              <h3>{{ isCreditCard(account) ? 'Recent card activity' : 'Recent activity' }}</h3>
              @if (activity().length) {
                <ul class="account-activity">
                  @for (row of activity(); track row.id) {
                    <li><span class="account-symbol"><svg [lucideIcon]="row.icon"></svg></span>
                      <span class="account-name"><strong>{{ row.merchant }}</strong><small>{{ dateLabel(row.date) }}</small></span>
                      <div class="account-activity-actions">
                        <span class="amount" [class.inflow]="row.amount > 0">{{ store.displayMoney(row.amount, row.currency, row.displayValue, true) }}</span>
                        @if (account.isManual && store.isOwner() && row.canEditAmount) {
                          <button type="button" class="icon-button" [attr.aria-label]="'Edit amount for ' + row.merchant"
                            title="Edit amount" (click)="amountEdit.set(row)"><svg lucideIcon="edit"></svg></button>
                        }
                      </div>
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
          </div>
          @if (store.isOwner() && isCreditCard(account)) {
            @for (card of [account]; track card.id) { <daymark-card-reward-editor class="account-column" [account]="card" /> }
          }
        </div> }
        @if (store.live) { <daymark-balance-history [accountId]="account.id" /> }
      }
    </ng-template>
    @if (amountEdit(); as entry) {
      <daymark-manual-amount-editor [row]="entry" (closed)="amountEdit.set(null)" (saved)="amountSaved()" (removed)="amountSaved()" />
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
  private readonly router = inject(Router);
  private readonly selectionQuery = toSignal(this.route.queryParamMap, { initialValue: this.route.snapshot.queryParamMap });
  readonly bankConnectionNotice = computed(() => {
    const status = this.selectionQuery().get('bankConnection');
    if (status === 'connected') return 'Bank connected. Daymark queued a sync.';
    if (status === 'account-selection') return 'The bank returned different or duplicate accounts. Check the selection and try again.';
    if (status === 'cancelled') return 'Bank authorization was cancelled.';
    return '';
  });
  readonly selection = signal<string | null>(null);
  private readonly balanceHistory = viewChild(BalanceHistory);
  /** One column: the account opens on its own once the list and its details no longer fit side by side. */
  readonly phoneLayout = workspaceWithin(700);
  readonly showArchived = signal(false);
  readonly archivedCount = computed(() => this.store.profile().accounts.filter(account => account.archived).length);
  readonly disconnecting = signal<BankStatus | null>(null);
  readonly lifecycleBusy = signal(false);
  readonly lifecycleError = signal('');
  readonly sections = computed(() => {
    const accountsByKind = new Map<AccountSectionKind, Account[]>();
    for (const account of this.store.profile().accounts) {
      if (account.archived && !this.showArchived()) continue;
      const kind = this.sectionKind(account);
      const accounts = accountsByKind.get(kind) ?? [];
      accounts.push(account);
      accountsByKind.set(kind, accounts);
    }
    return accountSections.flatMap(section => {
      const accounts = accountsByKind.get(section.kind);
      return accounts ? [{ ...section, accounts }] : [];
    });
  });
  /** Assets and amounts owed across accounts with a balance, one row per currency. */
  readonly summary = computed(() => {
    const accounts = this.store.profile().accounts.filter(account => account.balance !== null);
    const target = this.store.primaryCurrency();
    if (target && accounts.length && accounts.every(account => account.displayValue?.currency === target)) {
      return [{currency: target, ...totals(accounts.map(account => ({...account, balance: account.displayValue!.amount})))}];
    }
    return [...new Set(accounts.map(account => account.currency ?? 'USD'))]
      .map(currency => ({currency, ...totals(accounts.filter(account => (account.currency ?? 'USD') === currency))}));
  });
  readonly selected = computed(() => {
    const entries = this.store.profile().accounts;
    const selected = entries.find((account) => account.id === this.selection());
    return selected ?? (this.phoneLayout() ? null : this.sections()[0]?.accounts[0] ?? null);
  });
  readonly activity = computed(() => this.store.profile().transactions.filter((row) => row.accountId === this.selected()?.id).slice(0, 3));
  readonly amountEdit = signal<Transaction | null>(null);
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
    if (this.route.snapshot.queryParamMap.get('connect') === 'enablebank') {
      this.shell.openConnection(null, 'enablebank');
      void this.router.navigate([], {relativeTo: this.route, queryParams: {connect: null}, queryParamsHandling: 'merge', replaceUrl: true});
    }
  }

  sectionKind(account: Account): AccountSectionKind {
    if (account.isCrypto) return 'crypto';
    return account.kind === 'credit' && !isCreditCard(account) ? 'loan' : account.kind;
  }

  owed(account: Account): boolean { return account.kind === 'credit' || account.kind === 'loan'; }

  dueNote(account: Account): string {
    if (!account.due) return '';
    const days = Math.round((Date.parse(account.due + 'T12:00:00') - Date.parse(dateKey() + 'T12:00:00')) / 86400000);
    return days < 0 || days > 60 ? '' : days ? days === 1 ? 'Tomorrow' : 'In ' + days + ' days' : 'Today';
  }

  timestamp(value: string): string { return new Date(value).toLocaleString(); }

  providerLabel(source: string): string {
    return ({ibkr: 'Interactive Brokers', teller: 'Teller', enablebank: 'Enable Banking'} as Record<string, string>)[source] ?? 'Plaid';
  }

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

  async amountSaved(): Promise<void> {
    this.amountEdit.set(null);
    await this.refreshBalances();
  }

  async refreshBalances(): Promise<void> {
    await this.store.refresh();
    this.refreshBalanceHistory();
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

  cancelDisconnect(): void {
    this.disconnecting.set(null);
    this.lifecycleError.set('');
  }

  async disconnect(item: BankStatus): Promise<void> {
    if (await this.changeLifecycle('DELETE', '/connections/' + encodeURIComponent(item.id))) this.cancelDisconnect();
  }

  async archive(account: Account): Promise<void> {
    if (await this.changeLifecycle('PUT', '/accounts/' + encodeURIComponent(account.id) + '/archive',
      {archived: !account.archived}) && !account.archived && !this.showArchived()) this.selection.set(null);
  }

  private async changeLifecycle(method: string, path: string, body?: unknown): Promise<boolean> {
    const profile = this.store.activeId();
    if (!profile || this.lifecycleBusy() || !this.store.isOwner()) return false;
    this.lifecycleBusy.set(true);
    this.lifecycleError.set('');
    try {
      await this.store.api.profile(profile, method, path, body);
      await this.store.refresh();
      return profile === this.store.activeId();
    } catch (error) {
      this.lifecycleError.set(error instanceof Error ? error.message : 'Unable to update this account.');
      return false;
    } finally {
      this.lifecycleBusy.set(false);
    }
  }
}
