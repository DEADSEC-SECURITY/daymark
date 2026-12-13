import { FormSelect } from './form-select';
import { NgTemplateOutlet } from '@angular/common';
import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { CategorySymbol } from './category-symbol';
import { Icon } from './icon';
import { categoryLabel, categoryMatches, dateLabel, money, monthName, type Profile, type RefundBadge, type ReimbursementBadges, type Transaction } from './finance';
import { ManualAmountEditor } from './manual-account';
import { ReimbursementDialog } from './reimbursement-dialog';
import { PreviewStore } from './preview-store';
import { TransactionNotes } from './transaction-notes';
import { TransactionEditor } from './transaction-editor';
import { TransactionRefund } from './transaction-refund';
import { TransactionReimbursement } from './transaction-reimbursement';
import { TransactionWarranty } from './transaction-warranty';
import { TransactionTable } from './transaction-table';
import { Modal, PageTitle } from './ui';
import { workspaceWithin } from './viewport';

interface LedgerPage { rows: Omit<Transaction, 'icon'>[]; nextAfter: string | null }

function validMonth(value: string): boolean {
  return /^(?!0000)[0-9]{4}-(0[1-9]|1[0-2])$/.test(value);
}

@Component({
  selector: 'daymark-transactions',
  imports: [FormSelect, CategorySymbol, ManualAmountEditor, Modal, NgTemplateOutlet, PageTitle, ReimbursementDialog, TransactionTable, TransactionNotes, TransactionEditor, TransactionRefund, TransactionReimbursement, TransactionWarranty, RouterLink, Icon],
  template: `
    <daymark-page-title title="Transactions" [context]="context()">
      @if (store.live && store.isOwner()) {
        <div class="inline-actions">
          <button type="button" class="button" (click)="showReimbursements()">Reimbursements</button>
          <a class="button" routerLink="/review"><svg lucideIcon="review"></svg>Review inbox</a>
        </div>
      }
    </daymark-page-title>
    <div class="filters" aria-label="Transaction filters">
      <label class="search-field">
        <svg lucideIcon="search"></svg><span class="sr-only">Search transactions</span>
        <input type="search" maxlength="250" placeholder="Search transactions" [value]="query()" (input)="changeQuery($event)">
      </label>
      <label class="select-field"><span class="sr-only">Filter by account</span>
        <daymark-select>
          <select [value]="account()" (change)="changeAccount($event)">
            <option value="">All accounts</option>
            @for (item of store.profile().accounts; track item.id) { <option [value]="item.id">{{ item.name }}</option> }
          </select>
        </daymark-select>
      </label>
      <label class="select-field"><span class="sr-only">Filter by category</span>
        <daymark-select>
          <select [value]="category()" (change)="changeCategory($event)">
            <option value="">All categories</option>
            @for (item of store.profile().categories; track item.id) { <option [value]="item.id">{{ categoryName(item.id) }}</option> }
            <option value="uncategorized">Uncategorized</option>
          </select>
        </daymark-select>
      </label>
      @if (store.live) {
        <div class="month-filter">
          <label class="search-field month-field" [class.unset]="!period()"><span class="sr-only">Filter by month</span>
            <input type="month" [value]="period()" (change)="changePeriod($event)">
            @if (!period()) { <span class="month-placeholder" aria-hidden="true">All dates</span> }
          </label>
          @if (period()) {
            <button type="button" class="icon-button" aria-label="Clear month" (click)="clearPeriod()"><svg lucideIcon="x"></svg></button>
          }
        </div>
      } @else {
        <label class="select-field"><span class="sr-only">Filter by month</span>
          <daymark-select>
            <select [value]="period()" (change)="changePeriod($event)">
              <option value="">All dates</option>
              @for (month of periods(); track month) { <option [value]="month">{{ monthLabel(month) }}</option> }
            </select>
          </daymark-select>
        </label>
      }
    </div>
    @if (reportCurrency()) {
      <p class="report-filter-note">
        <span>{{ reportFlow() === 'income' ? 'Income' : reportFlow() === 'spending' ? 'Spending' : 'Report results' }} · {{ reportCurrency() }}</span>
        <button type="button" class="text-action" (click)="clearReportFilter()">Clear report filter</button>
      </p>
    }
    @let row = detail();
    <div class="transaction-layout" [class.with-detail]="row && !sheetLayout()">
      <section class="panel ledger-panel">
        @if (summary(); as totals) {
          <header class="ledger-summary">
            <strong>{{ totals.label }}</strong>
            @if (totals.flows; as flows) {
              <p class="ledger-totals secondary">
                <span>Spent <strong>{{ money(flows.spent, false, flows.currency) }}</strong></span>
                <span>Received <strong>{{ money(flows.received, false, flows.currency) }}</strong></span>
                <span>Net <strong>{{ money(flows.net, true, flows.currency) }}</strong></span>
              </p>
            }
          </header>
        }
        @if (selectingPurchases()) {
          <div class="reimbursement-selection">
            <span role="status">
              @if (selectedPurchases().size) {
                <strong>{{ selectedPurchases().size }} selected</strong>@if (selectionTotal()) { <span class="secondary"> · {{ selectionTotal() }}</span> }
              } @else { <span class="secondary">Select purchases in the same currency.</span> }
            </span>
            <div class="inline-actions">
              <button type="button" class="button" (click)="endPurchaseSelection()">Cancel selection</button>
              <button type="button" class="button primary" [disabled]="!selectedPurchases().size" (click)="trackSelectedPurchases()">Track reimbursement</button>
            </div>
          </div>
          @if (selectionError()) { <p class="form-error" role="alert">{{ selectionError() }}</p> }
        }
        <daymark-transaction-table [profile]="store.profile()" [rows]="filtered()" [selected]="row?.id ?? null"
          [grouped]="true" [selectingPurchases]="selectingPurchases()" [selectedPurchases]="selectedPurchaseIds()"
          (purchaseToggled)="togglePurchase($event)" (picked)="pick($event)" />
        @if (pageError()) { <p class="form-error" role="alert">{{ pageError() }}</p> }
        @if (selection() && linkedError()) { <p class="form-error" role="alert">{{ linkedError() }}</p> }
        @if (loading()) { <p class="secondary" role="status">Loading transactions…</p> }
        @if (store.live && (loaded()?.nextAfter || pageError())) {
          <button type="button" class="button" [disabled]="loading()" (click)="loadHistory(loaded()?.nextAfter ?? null)">
            {{ pageError() ? 'Retry' : 'Load more transactions' }}
          </button>
        }
      </section>
      @if (row && !sheetLayout()) {
        <section class="panel transaction-detail" aria-label="Transaction details" aria-live="polite">
          <header class="panel-heading"><h2>Transaction details</h2>
            <div class="transaction-detail-actions">
              @if (canEditAmount(row)) {
                <button class="icon-button" type="button" aria-label="Edit transaction amount" title="Edit amount"
                  (click)="amountEdit.set(row)"><svg lucideIcon="edit"></svg></button>
              }
              <button class="icon-button" type="button" aria-label="Close transaction details" (click)="pick(null)"><svg lucideIcon="x"></svg></button>
            </div>
          </header>
          <ng-container [ngTemplateOutlet]="detailContent" />
        </section>
      }
    </div>
    @if (row && sheetLayout()) {
      <daymark-modal title="Transaction details" [sheet]="true" (dismissed)="pick(null)">
        @if (canEditAmount(row)) {
          <button modal-header-action class="icon-button" type="button" aria-label="Edit transaction amount" title="Edit amount"
            (click)="amountEdit.set(row)"><svg lucideIcon="edit"></svg></button>
        }
        <ng-container [ngTemplateOutlet]="detailContent" />
      </daymark-modal>
    }
    @if (amountEdit(); as entry) {
      <daymark-manual-amount-editor [row]="entry" (closed)="amountEdit.set(null)" (saved)="amountSaved($event)" (removed)="manualRemoved()" />
    }
    @if (reimbursementDialog(); as dialog) {
      <daymark-reimbursement-dialog [purchases]="dialog.purchases"
        (closed)="reimbursementDialog.set(null)" (selecting)="beginPurchaseSelection()"
        (changed)="refreshReimbursements()" (opened)="reimbursementDialog.set(null); openRelated($event)" />
    }
    @if (!row && status()) { <p class="change-status" role="status">{{ status() }}</p> }
    <ng-template #detailContent>
      @if (detail(); as row) {
          @let categoryText = row.categoryId ? categoryName(row.categoryId) : 'Uncategorized';
          <div class="detail-head">
            <span class="detail-symbol"><daymark-category-symbol [category]="categoryEntry(row.categoryId)" [size]="22" /></span>
            <p class="detail-merchant"><strong>{{ row.merchant }}</strong>
              <span class="secondary">{{ dateLabel(row.date, true) }} · {{ accountName(row.accountId) }}</span></p>
          </div>
          <p class="detail-amount">
            <span class="transaction-amount amount" [class.inflow]="row.amount > 0">{{ money(row.amount, true, row.currency) }}</span>
            @if (row.displayValue; as converted) {
              @if (converted.currency === store.primaryCurrency() && converted.currency !== row.currency) {
                <span class="secondary">{{ money(converted.amount, true, converted.currency) }}
                  @if (converted.rateDate) { · ECB rate {{ dateLabel(converted.rateDate) }} }</span>
              }
            }
            <span class="pill">{{ row.pending ? 'Pending' : 'Posted' }}</span>
          </p>
          @if (store.live && store.isOwner() && (!row.reimbursement || row.reimbursement.role === 'possible') &&
               !row.transfer && (row.amount < 0 || (row.amount > 0 && !row.pending))) {
            <daymark-transaction-refund [row]="row" (opened)="openRelated($event)" (changed)="updateRefunds($event)" />
          }
          @if (store.live && store.isOwner()) {
            <daymark-transaction-reimbursement [row]="row" (opened)="openRelated($event)" (changed)="updateReimbursements($event)"
              (selecting)="beginPurchaseSelection($event)" />
          }
          <dl class="detail-facts">
            <div><dt>Category</dt><dd>
              @if (store.canEdit() && row.categorySource !== 'refund' && !editing()) {
                <button type="button" class="button category-button" [attr.aria-label]="'Change category, currently ' + categoryText"
                  (click)="startCategoryEdit(row.categoryId)">
                  <daymark-category-symbol [category]="categoryEntry(row.categoryId)" />{{ categoryText }}<svg lucideIcon="chevron-down"></svg>
                </button>
              } @else {
                <span class="category-with-icon">
                  <daymark-category-symbol [category]="categoryEntry(row.categoryId)" />{{ categoryText }}
                </span>
              }
            </dd></div>
            @if (row.description && row.description !== row.merchant) {
              <div><dt>Original statement</dt><dd class="import-text">{{ row.description }}</dd></div>
            }
            @if (row.monarchDetails; as details) {
              @if (details.category) { <div><dt>Monarch category</dt><dd class="import-text">{{ details.category }}</dd></div> }
              @if (details.notes) { <div><dt>Monarch notes</dt><dd class="import-text">{{ details.notes }}</dd></div> }
              @if (details.tags) { <div><dt>Monarch tags</dt><dd class="import-text">{{ details.tags }}</dd></div> }
            }
          </dl>
          @if (row.categoryRule; as rule) {
            <p class="category-reason secondary">
              @if (rule.fromCorrection) { Matched your saved correction for {{ rule.phrase }}. }
              @else if (rule.match === 'merchant') { Matched merchant “{{ rule.phrase }}”. }
              @else { Matched keyword “{{ rule.phrase }}”. }
            </p>
          } @else if (row.categorySource === 'provider') {
            <p class="category-reason secondary">{{ row.categoryReason === 'Statement cues'
              ? 'Automatically assigned from the transaction description.' : row.categoryReason === 'Merchant category code'
              ? 'Automatically assigned using the merchant category code.' : row.categoryReason === 'Bank transaction code'
              ? 'Automatically assigned using the bank transaction code.' : 'Automatically assigned using Plaid’s category.' }}</p>
          } @else if (row.categorySource === 'refund') {
            <p class="category-reason secondary">Uses the original purchase’s category.</p>
          } @else if (row.categoryReason) {
            <p class="category-reason secondary">Matched “{{ row.categoryReason }}”.</p>
          } @else if (row.categorySource === 'manual') {
            <p class="category-reason secondary">Set manually</p>
          }
          @if (store.canEdit() && row.categorySource !== 'refund' && editing()) {
              <form class="category-edit" data-defer-pwa-update (submit)="saveCategory($event, row.id, categoryChoice(), remember())">
                <label class="select-field"><span class="sr-only">Assign category</span>
                  <daymark-select>
                    <select (change)="categoryChoice.set(selectValue($event)); remember.set(false)">
                      <option value="" [selected]="!row.categoryId">Uncategorized</option>
                      @for (item of store.categoryChoices(); track item.id) {
                        <option [value]="item.id" [selected]="item.id === row.categoryId">{{ categoryName(item.id) }}</option>
                      }
                    </select>
                  </daymark-select>
                </label>
                @if (store.isOwner() && row.merchant && !row.transfer && categoryChoice() && categoryChoice() !== row.categoryId) {
                  <label class="category-remember">
                    <input type="checkbox" [checked]="remember()" (change)="remember.set(!remember())">
                    <span>Remember for future transactions from {{ row.merchant }}</span>
                  </label>
                }
                <button type="submit" class="button primary">Save</button>
                <button type="button" class="button" (click)="editing.set(false)">Cancel</button>
              </form>
          }
          <p class="change-status" role="status">{{ status() }}</p>
          @if (store.live && store.isOwner()) {
            <daymark-transaction-editor [row]="row" (changed)="updateRow($event)" />
            <daymark-transaction-notes [profileId]="store.activeId()" [transactionId]="row.id" />
            <daymark-transaction-warranty [row]="row" />
          }
      }
    </ng-template>
  `,
})
export default class Transactions {
  readonly amountEdit = signal<Transaction | null>(null);
  readonly reimbursementDialog = signal<{purchases: Transaction[]} | null>(null);
  readonly selectingPurchases = signal(false);
  readonly selectedPurchases = signal<ReadonlyMap<string, Transaction>>(new Map());
  readonly selectedPurchaseIds = computed(() => new Set(this.selectedPurchases().keys()));
  /** The running total of ticked purchases, shown while they share one currency. */
  readonly selectionTotal = computed(() => {
    const rows = [...this.selectedPurchases().values()];
    const currencies = new Set(rows.map(row => row.currency));
    return currencies.size === 1 ? money(rows.reduce((sum, row) => sum - row.amount, 0), false, rows[0].currency) : '';
  });
  readonly selectionError = signal('');
  readonly store = inject(PreviewStore);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly routeParams = toSignal(this.route.queryParamMap, {initialValue: this.route.snapshot.queryParamMap});
  readonly money = money;
  readonly dateLabel = dateLabel;
  readonly query = signal('');
  readonly account = signal(this.route.snapshot.queryParamMap.get('account') ?? '');
  readonly category = signal(this.route.snapshot.queryParamMap.get('category') ?? '');
  private readonly linkedMonth = this.route.snapshot.queryParamMap.get('month') ?? '';
  readonly period = signal(validMonth(this.linkedMonth) ? this.linkedMonth :
    (this.account() || this.store.live || this.route.snapshot.queryParamMap.has('currency') ? '' : '2026-12'));
  readonly reportCurrency = signal(this.route.snapshot.queryParamMap.get('currency') ?? '');
  readonly reportStart = signal(this.route.snapshot.queryParamMap.get('start') ?? '');
  readonly reportEnd = signal(this.route.snapshot.queryParamMap.get('end') ?? '');
  readonly reportMerchant = signal(this.route.snapshot.queryParamMap.get('merchant') ?? '');
  readonly reportExactMerchant = signal(this.route.snapshot.queryParamMap.get('exact_merchant') ?? '');
  readonly reportTag = signal(this.route.snapshot.queryParamMap.get('tag') ?? '');
  readonly reportPrimaryTag = signal(this.route.snapshot.queryParamMap.get('primary_tag'));
  readonly reportFlow = signal(this.route.snapshot.queryParamMap.get('flow') ?? '');
  /** Details open as a sheet once the content area is too narrow to keep them beside the table. */
  readonly sheetLayout = workspaceWithin(860);
  readonly selection = signal<string | null>(this.route.snapshot.queryParamMap.get('selected'));
  readonly linkedError = signal('');
  private readonly linkedRow = signal<{profile: string; row: Transaction} | null>(null);
  readonly editing = signal(false);
  readonly categoryChoice = signal('');
  readonly remember = signal(false);
  readonly status = signal('');
  private readonly history = signal<{ key: string; rows: Transaction[]; nextAfter: string | null } | null>(null);
  readonly loading = signal(false);
  readonly pageError = signal('');
  private requestCount = 0;
  private readonly historyFilter = computed(() => new URLSearchParams(Object.entries({
    account: this.account(), category: this.category(), query: this.query().trim(), month: this.period(),
    currency: this.reportCurrency(), posted_only: this.reportCurrency() || this.routeParams().get('posted_only') === 'true' ? 'true' : 'false',
    start: this.reportStart(), end: this.reportEnd(), merchant: this.reportMerchant(), exact_merchant: this.reportExactMerchant(),
    tag: this.reportTag(), flow: this.reportFlow(),
    ...(this.reportPrimaryTag() === null ? {} : {primary_tag: this.reportPrimaryTag() ?? ''}),
  }).filter(([key, value]) => value || key === 'primary_tag')).toString());
  private readonly historyKey = computed(() => [this.store.activeId(), this.store.primaryCurrency(), this.historyFilter()].join('?'));
  readonly loaded = computed(() => {
    const page = this.history();
    return page?.key === this.historyKey() ? page : null;
  });
  private profileId = this.store.profile().id;
  readonly context = computed(() => [this.store.isOwner() ? '' : this.store.canEdit() ? 'Household editor' : 'Shared · View only',
    this.reportStart() && this.reportEnd() ? this.dateLabel(this.reportStart(), true) + ' – ' + this.dateLabel(this.reportEnd(), true) : '',
  ].filter(Boolean).join(' · '));
  readonly periods = computed(() => [...new Set(this.store.profile().transactions.map((row) => row.date.slice(0, 7)))].sort().reverse());
  readonly filtered = computed(() => {
    if (this.store.live) return this.loaded()?.rows ?? [];
    const profile = this.store.profile();
    const query = this.query().trim().toLowerCase();
    return profile.transactions.filter((row) =>
      (!this.period() || row.date.startsWith(this.period())) &&
      (!this.account() || row.accountId === this.account()) &&
      (this.reportCurrency() ? this.matchesSampleReport(profile, row) : categoryMatches(profile.categories, row, this.category())) &&
      (!query || [row.merchant, row.description, this.accountName(row.accountId),
        row.categoryId ? this.categoryName(row.categoryId) : 'Uncategorized']
        .some((value) => value.toLowerCase().includes(query))));
  });
  readonly summary = computed(() => {
    const rows = this.filtered();
    if (!rows.length) return null;
    const partial = this.store.live && !!this.loaded()?.nextAfter;
    const query = this.query().trim();
    const label = (partial ? 'Latest ' : '') + (rows.length === 1 ? '1 transaction' : rows.length + ' transactions') +
      (query ? ' for “' + query + '”' : '');
    if (partial) return {label, flows: null};
    const included = rows.filter(row => !row.transfer);
    const target = this.store.primaryCurrency();
    const currencies = new Set((included.length ? included : rows).map(row => row.currency ?? 'USD'));
    const converted = target && included.every(row => row.currency === target || row.displayValue?.currency === target);
    if (!converted && currencies.size !== 1) return {label, flows: null};
    let spent = 0;
    let received = 0;
    for (const row of included) {
      const amount = converted && row.currency !== target ? row.displayValue!.amount : row.amount;
      if (amount < 0 || row.categorySource === 'refund') spent -= amount;
      else received += amount;
    }
    return {label, flows: {spent, received, net: received - spent, currency: converted ? target : [...currencies][0]}};
  });
  readonly detail = computed(() => {
    const id = this.selection();
    const remote = this.linkedRow();
    return this.filtered().find(row => row.id === id)
      ?? (remote?.row.id === id && remote.profile === this.store.activeId() ? remote.row : undefined);
  });

  private matchesSampleReport(profile: Profile, row: Transaction): boolean {
    const tags = (row.tags ?? []).map(tag => tag.toLowerCase());
    const tag = this.reportTag().trim().toLowerCase();
    const first = this.reportPrimaryTag();
    if (row.pending || (row.currency ?? 'USD') !== this.reportCurrency() ||
      (this.reportStart() && row.date < this.reportStart()) || (this.reportEnd() && row.date > this.reportEnd()) ||
      !row.merchant.toLowerCase().includes(this.reportMerchant().trim().toLowerCase()) ||
      (this.reportExactMerchant() && row.merchant !== this.reportExactMerchant()) ||
      (tag && !tags.includes(tag)) || (first !== null && (tags[0] ?? '') !== first)) return false;
    const validSplit = row.splits?.length && row.splits.reduce((sum, part) => sum + part.amount, 0) === row.amount;
    return (validSplit ? row.splits! : [row]).some(part => {
      const entry = profile.categories.find(candidate => candidate.id === part.categoryId);
      if (entry?.kind === 'transfer' || (!part.categoryId && row.transfer)) return false;
      const flow = entry?.kind === 'income' || (!part.categoryId && part.amount > 0) ? 'income' : 'spending';
      const category = this.category();
      return (!this.reportFlow() || flow === this.reportFlow()) && (!category || category === part.categoryId ||
        category === entry?.parentId || (category === 'uncategorized' && !part.categoryId));
    });
  }

  constructor() {
    effect(() => {
      const id = this.store.profile().id;
      if (id === this.profileId) return;
      this.profileId = id;
      this.reimbursementDialog.set(null);
      this.endPurchaseSelection();
      this.query.set('');
      this.account.set('');
      this.category.set('');
      this.period.set(this.store.live ? '' : '2026-12');
      this.clearReportFilter();
      this.pick(null);
    });
    if (this.store.live) {
      effect(() => {
        const id = this.routeParams().get('selected');
        untracked(() => this.pick(id));
      });
      effect(cleanup => {
        const id = this.selection();
        const profile = this.store.activeId();
        if (!id || !profile || this.detail()) return;
        let current = true;
        cleanup(() => { current = false; });
        void this.store.api.profile<Omit<Transaction, 'icon'>>(profile, 'GET', '/transactions/' + encodeURIComponent(id))
          .then(row => {
            if (current) this.linkedRow.set({profile, row: {...row, icon: row.transfer ? 'arrow-left-right' : 'wallet'}});
          }).catch(() => {
            if (current) this.linkedError.set('This transaction could not be opened.');
          });
      });
      effect(cleanup => {
        this.historyKey();
        if (!this.store.activeId()) return;
        this.pageError.set('');
        this.loading.set(true);
        const timer = setTimeout(() => void this.loadHistory(), 160);
        cleanup(() => clearTimeout(timer));
      });
    }
  }

  async loadHistory(after: string | null = null): Promise<void> {
    const key = this.historyKey();
    const request = ++this.requestCount;
    const previous = after ? this.loaded()?.rows ?? [] : [];
    const path = '/transactions?' + this.historyFilter() + (after ? '&after=' + encodeURIComponent(after) : '');
    this.loading.set(true);
    this.pageError.set('');
    try {
      const page = await this.store.api.profile<LedgerPage>(this.store.activeId(), 'GET', path);
      if (key === this.historyKey() && request === this.requestCount) {
        const rows = page.rows.map<Transaction>(row => ({ ...row, icon: row.transfer ? 'arrow-left-right' : 'wallet' }));
        this.history.set({ key, rows: [...previous, ...rows], nextAfter: page.nextAfter });
      }
    } catch (error) {
      if (key === this.historyKey() && request === this.requestCount) {
        this.pageError.set(error instanceof Error ? error.message : 'Unable to load transactions.');
      }
    } finally {
      if (key === this.historyKey() && request === this.requestCount) this.loading.set(false);
    }
  }

  readonly monthLabel = monthName;

  accountName(id: string): string {
    return this.store.profile().accounts.find((entry) => entry.id === id)?.name ?? 'Account';
  }

  categoryName(id: string): string {
    return categoryLabel(this.store.profile().categories, id);
  }

  categoryEntry(id: string | null) {
    return this.store.profile().categories.find(entry => entry.id === id);
  }

  pick(id: string | null): void {
    this.amountEdit.set(null);
    this.selection.set(id);
    this.editing.set(false);
    this.status.set('');
    this.linkedError.set('');
  }

  openRelated(id: string): void {
    this.pick(id);
    void this.router.navigate([], {relativeTo: this.route, queryParams: {selected: id}, queryParamsHandling: 'merge'});
  }

  changeQuery(event: Event): void {
    this.query.set((event.target as HTMLInputElement).value);
    this.pick(null);
  }

  changeAccount(event: Event): void {
    this.account.set(this.selectValue(event));
    this.pick(null);
  }

  changeCategory(event: Event): void {
    this.category.set(this.selectValue(event));
    this.pick(null);
  }

  changePeriod(event: Event): void {
    this.period.set(this.selectValue(event));
    this.pick(null);
  }

  clearPeriod(): void {
    this.period.set('');
    this.pick(null);
  }

  updateRow(updated: Omit<Transaction, 'icon'>): void {
    this.history.update(page => page && ({ ...page, rows: page.rows.map(row => row.id === updated.id ? { ...row, ...updated } : row) }));
    this.linkedRow.update(entry => entry?.row.id === updated.id ? {...entry, row: {...entry.row, ...updated}} : entry);
    void this.store.refresh();
  }

  canEditAmount(row: Transaction): boolean {
    return this.store.isOwner() && !!row.canEditAmount &&
      this.store.profile().accounts.some(account => account.id === row.accountId && account.isManual);
  }

  amountSaved(row: Omit<Transaction, 'icon'>): void {
    this.amountEdit.set(null);
    this.updateRow(row);
  }

  manualRemoved(): void {
    this.pick(null);
    this.linkedRow.set(null);
    void this.store.refresh();
    void this.loadHistory();
  }

  showReimbursements(): void {
    this.reimbursementDialog.set({purchases: []});
  }

  /** Starts ticking purchases for one reimbursement, optionally with one already chosen. */
  beginPurchaseSelection(first?: Transaction): void {
    this.reimbursementDialog.set(null);
    this.pick(null);
    this.endPurchaseSelection();
    if (first) this.selectedPurchases.set(new Map([[first.id, first]]));
    this.selectingPurchases.set(true);
  }

  endPurchaseSelection(): void {
    this.selectingPurchases.set(false);
    this.selectedPurchases.set(new Map());
    this.selectionError.set('');
  }

  togglePurchase(row: Transaction): void {
    const selected = new Map(this.selectedPurchases());
    if (!selected.delete(row.id)) selected.set(row.id, row);
    this.selectedPurchases.set(selected);
    this.selectionError.set('');
  }

  trackSelectedPurchases(): void {
    const rows = [...this.selectedPurchases().values()];
    if (rows.length > 50) this.selectionError.set('Choose up to 50 purchases per reimbursement.');
    else if (new Set(rows.map(row => row.currency)).size > 1) this.selectionError.set('Choose purchases in the same currency.');
    else if (rows.length) this.trackPurchases(rows);
  }

  trackPurchases(purchases: Transaction[]): void {
    this.reimbursementDialog.set({purchases});
  }

  refreshReimbursements(): void {
    this.endPurchaseSelection();
    this.linkedRow.set(null);
    void this.loadHistory();
  }

  updateReimbursements(badges: ReimbursementBadges): void {
    const apply = (row: Transaction): Transaction => row.id in badges ? {...row, reimbursement: badges[row.id]} : row;
    this.history.update(page => page && ({...page, rows: page.rows.map(apply)}));
    this.linkedRow.update(entry => entry && ({...entry, row: apply(entry.row)}));
  }

  updateRefunds(badges: Record<string, RefundBadge | null>): void {
    const apply = (row: Transaction): Transaction => {
      if (!(row.id in badges)) return row;
      const refund = badges[row.id];
      return {...row, refund, pending: row.pending && refund?.status !== 'linked'};
    };
    this.history.update(page => page && ({...page, rows: page.rows.map(apply)}));
    this.linkedRow.update(entry => entry && ({...entry, row: apply(entry.row)}));
    void this.loadHistory();
    void this.store.refresh();
  }

  clearReportFilter(): void {
    this.reportCurrency.set('');
    this.reportStart.set('');
    this.reportEnd.set('');
    this.reportMerchant.set('');
    this.reportExactMerchant.set('');
    this.reportTag.set('');
    this.reportPrimaryTag.set(null);
    this.reportFlow.set('');
    this.pick(null);
  }

  startCategoryEdit(categoryId: string | null): void {
    this.categoryChoice.set(categoryId ?? '');
    this.remember.set(false);
    this.editing.set(true);
  }

  async saveCategory(event: Event, id: string, value: string, remember: boolean): Promise<void> {
    event.preventDefault();
    const key = this.historyKey();
    const message = await this.store.setCategory(id, value || null, remember);
    if (key !== this.historyKey()) return;
    this.status.set(message);
    if (this.store.live && message === 'Category updated.') {
      const patch = {categoryId: value || null, categorySource: 'manual' as const, categoryReason: undefined};
      this.history.update(page => page && ({ ...page, rows: page.rows.map(row => row.id === id
        ? { ...row, ...patch } : row) }));
      this.linkedRow.update(entry => entry?.row.id === id ? {...entry, row: {...entry.row, ...patch}} : entry);
      void this.loadHistory();
    }
    this.editing.set(false);
  }

  selectValue(event: Event): string {
    return (event.target as HTMLSelectElement).value;
  }
}
