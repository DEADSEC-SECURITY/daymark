import { NgTemplateOutlet } from '@angular/common';
import { Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { BalanceHistory } from './balance-history';
import { Icon } from './icon';
import { accountIcon } from './fixtures';
import { dateLabel, money } from './finance';
import { MonarchImport } from './monarch-import';
import { PreviewStore } from './preview-store';
import { Shell } from './shell';
import { Modal, PageTitle } from './ui';
import { viewportMatches } from './viewport';

@Component({
  selector: 'daymark-accounts',
  imports: [BalanceHistory, Modal, MonarchImport, NgTemplateOutlet, PageTitle, RouterLink, Icon],
  template: `
    <daymark-page-title title="Accounts" [context]="context()">
      @if (store.isOwner()) {
        <div class="account-actions">
          @if (store.live) {
            <button class="button" type="button" [disabled]="!store.profile().accounts.length" (click)="importProfile.set(store.activeId())">Import from Monarch</button>
          }
          <button class="button" type="button" (click)="shell.openConnection()"><svg lucideIcon="plus"></svg>Add account</button>
        </div>
      }
    </daymark-page-title>
    @if (importProfile() === store.activeId() && store.isOwner()) {
      <daymark-monarch-import (closed)="importProfile.set(null)" (imported)="imported($event)" />
    }
    @if (importNote()?.profile === store.activeId()) { <p class="change-status" role="status">{{ importNote()?.message }}</p> }
    <div class="account-layout">
      <section class="panel account-picker">
        <h2>{{ store.isOwner() ? 'Your accounts' : 'Shared accounts' }}</h2>
        <ul class="account-list">
          @for (account of store.profile().accounts; track account.id) {
            <li><button type="button" class="account-row" [class.active]="account.id === selected()?.id"
                [attr.aria-pressed]="account.id === selected()?.id" (click)="selection.set(account.id)">
              <svg [lucideIcon]="accountIcon(account.kind)"></svg>
              <span class="account-name"><strong>{{ account.name }}</strong><small>{{ account.institution }} · ••{{ account.mask }}</small></span>
              <strong class="amount">{{ account.balance === null ? '—' : money(account.balance, false, account.currency) }}</strong>
            </button></li>
          } @empty { <li class="empty">No accounts connected yet.</li> }
        </ul>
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
        <p class="secondary account-meta">{{ account.institution }} · ••{{ account.mask }}</p>
        <div class="account-facts">
          <div class="metric"><span>Current balance</span><strong>{{ account.balance === null ? 'Sync pending' : money(account.balance, false, account.currency) }}</strong></div>
          @if (account.kind === 'credit' && !store.live) {
            <div class="metric"><span>Statement balance</span><strong>{{ account.statement === undefined ? '—' : money(account.statement) }}</strong></div>
            <div class="metric"><span>Payment due</span><strong>{{ account.due ? dateLabel(account.due) : '—' }}</strong></div>
          }
        </div>
        <h3>{{ account.kind === 'credit' ? 'Recent card activity' : 'Recent activity' }}</h3>
        @if (activity().length) {
          <ul class="account-activity">
            @for (row of activity(); track row.id) {
              <li><svg [lucideIcon]="row.icon"></svg><strong>{{ row.merchant }}</strong>
                <span class="secondary">{{ dateLabel(row.date) }}</span>
                <span class="amount" [class.inflow]="row.amount > 0">{{ money(row.amount, true, row.currency) }}</span>
              </li>
            }
          </ul>
          <a class="text-action" routerLink="/transactions" [queryParams]="{account: account.id}">View transactions <svg lucideIcon="arrow-right"></svg></a>
        } @else {
          <p class="empty">{{ account.balance === null ? 'Awaiting the first sync.' : 'No transactions yet.' }}</p>
        }
        @if (store.live) { <daymark-balance-history [accountId]="account.id" [revision]="historyRevision()" /> }
      }
    </ng-template>
    @if (store.live && store.bankStatus().length) {
      <section class="panel settings-panel">
        <header class="panel-heading"><h2>Bank connections</h2>
          <div class="account-actions">
            @if (store.isOwner()) { <button type="button" class="button" (click)="sync()" [disabled]="syncing()">Sync now</button> }
            <button type="button" class="button" (click)="store.refresh()">Refresh status</button>
          </div>
        </header>
        <ul class="rule-list">
          @for (item of store.bankStatus(); track item.id) {
            <li><div class="panel-heading"><strong>{{ item.institution }}</strong>
              @if (item.status === 'reconnect' && store.isOwner() && item.environment === store.api.session()?.plaidEnvironment) {
                <button type="button" class="button" [attr.aria-label]="'Reconnect ' + item.institution" (click)="shell.openConnection(item)">Reconnect</button>
              }
              </div><p class="secondary">{{ item.status === 'ready' ? 'Synced' : item.status === 'reconnect' ? 'Reconnect required' : item.status === 'retry' ? 'Sync will retry' : 'Sync queued' }}</p>
              <p class="secondary">Last import {{ item.lastImportAt ? timestamp(item.lastImportAt) : 'pending' }} · Bank updated {{ item.sourceUpdatedAt ? timestamp(item.sourceUpdatedAt) : 'unavailable' }}</p></li>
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
  readonly selection = signal<string | null>(null);
  readonly phoneLayout = viewportMatches('(max-width: 640px)');
  readonly selected = computed(() => {
    const entries = this.store.profile().accounts;
    const selected = entries.find((account) => account.id === this.selection());
    return selected ?? (this.phoneLayout() ? null : entries.find((account) => account.kind === 'credit') ?? entries[0] ?? null);
  });
  readonly activity = computed(() => this.store.profile().transactions.filter((row) => row.accountId === this.selected()?.id).slice(0, 3));
  readonly syncing = signal(false);
  readonly note = signal('');
  readonly importProfile = signal<string | null>(null);
  readonly importNote = signal<{ profile: string; message: string } | null>(null);
  readonly historyRevision = signal(0);
  readonly context = computed(() => (this.store.isOwner() ? '' : 'Shared · View only · ') +
    (this.store.live ? (this.store.profile().updated ? 'Last import ' + this.store.profile().updated : 'Waiting for bank data') :
      'Updated today at ' + this.store.profile().updated));

  timestamp(value: string): string { return new Date(value).toLocaleString(); }

  imported(result: { imported: number; skipped: number }): void {
    this.importProfile.set(null);
    this.historyRevision.update(revision => revision + 1);
    this.importNote.set({ profile: this.store.activeId(), message: `Imported ${result.imported} · Skipped ${result.skipped}` });
  }

  async sync(): Promise<void> {
    this.syncing.set(true);
    try { await this.store.startSync(); this.note.set('Sync requested.'); }
    catch (error) { this.note.set(error instanceof Error ? error.message : 'Unable to start sync.'); }
    finally { this.syncing.set(false); }
  }
}
