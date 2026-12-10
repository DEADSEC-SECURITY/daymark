import { FormSelect } from './form-select';
import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';
import { CategorySymbol } from './category-symbol';
import { categoryLabel, dateLabel, money, type Transaction } from './finance';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { TransactionEditor } from './transaction-editor';
import { PageTitle } from './ui';
import { WorkflowResource } from './workflow-tools';

type LedgerRow = Omit<Transaction, 'icon'>;
interface ActivityFlag {
  id: string; date: string; merchant: string; currency: string; amount: number;
  reasons: string[]; duplicateOf: string | null;
}
interface Queue { count: number; rows: LedgerRow[]; unusual?: ActivityFlag[] }

@Component({
  selector: 'daymark-review',
  imports: [CategorySymbol, FormSelect, Icon, PageTitle, TransactionEditor, RouterLink],
  template: `
    <daymark-page-title title="Review" [badge]="resource.data()?.count ? resource.data()!.count + ' to review' : ''">
      <a class="button" routerLink="/transactions">All transactions</a>
    </daymark-page-title>
    @if (!store.isOwner()) {
      <section class="panel workflow-panel"><p class="empty">The transaction review inbox is available to the profile owner.</p></section>
    } @else if (!store.live) {
      <section class="panel workflow-panel"><p class="empty">Sign in to review transactions, apply categories in bulk, and edit splits.</p></section>
    } @else {
      @if (resource.error()) { <p class="form-error" role="alert">{{ resource.error() }}</p> }
      @if (resource.status()) { <p class="status-note" role="status">{{ resource.status() }}</p> }
      @if (resource.loading()) { <p class="empty" role="status">Loading transactions…</p> }
      @if (resource.data(); as data) {
        <div class="review-layout" [class.review-selected]="item()">
          <section class="panel workflow-panel">
            <div class="workflow-toolbar review-toolbar">
              <label class="check-line">
                <input type="checkbox" [checked]="allSelected()" [indeterminate]="selected().size > 0 && !allSelected()"
                  [disabled]="!data.rows.length" (change)="selectAll($any($event.target).checked)">
                {{ selected().size ? selected().size + ' selected' : 'Select all shown' }}
              </label>
              @if (selected().size) {
                <div class="inline-actions">
                  <label class="workflow-field"><span class="sr-only">Bulk category</span><daymark-select><select #category>
                    <option value="">Choose category</option>
                    <option value="uncategorized">Uncategorized</option>
                    @for (entry of store.categoryChoices(); track entry.id) { <option [value]="entry.id">{{ categoryName(entry.id) }}</option> }
                  </select></daymark-select></label>
                  <button class="button" type="button" [disabled]="resource.saving()" (click)="categorize(category.value)">Categorize</button>
                  <button class="button primary" type="button" [disabled]="resource.saving()" (click)="bulk({review_status: 'reviewed'}, 'Marked reviewed.')"><svg lucideIcon="check"></svg>Mark reviewed</button>
                </div>
              }
            </div>
            <ul class="workflow-list review-list">
              @for (row of data.rows; track row.id) {
                <li [class.active-row]="row.id === current()">
                  <input type="checkbox" [attr.aria-label]="'Select ' + row.merchant + ' on ' + date(row.date)"
                    [checked]="selected().has(row.id)" (change)="select(row.id, $any($event.target).checked)">
                  <button class="review-item" type="button" [attr.aria-expanded]="row.id === current()" (click)="current.set(row.id)">
                    <span class="account-symbol"><daymark-category-symbol [category]="categoryEntry(row.categoryId)" [size]="18" /></span>
                    <span class="account-name"><strong>{{ row.merchant }}</strong>
                      <small>{{ date(row.date) }}
                        @if (row.categoryId) { · {{ categoryName(row.categoryId) }} } @else { <span class="pill notice">Uncategorized</span> }
                      </small></span>
                    <span class="amount" [class.inflow]="row.amount > 0">{{ money(row.amount, true, row.currency) }}</span>
                  </button>
                </li>
              } @empty { <li class="empty">You’re caught up. Flag any transaction to send it here.</li> }
            </ul>
            @if (data.count > data.rows.length) { <p class="secondary">Showing {{ data.rows.length }} of {{ data.count }}. More transactions appear as you review these.</p> }
          </section>
          @if (item(); as row) {
            <aside class="panel workflow-panel review-detail">
              <header class="panel-heading"><h2>Reviewing</h2>
                <button class="icon-button" type="button" aria-label="Close transaction" (click)="current.set(null)"><svg lucideIcon="x"></svg></button></header>
              <div class="detail-head">
                <span class="detail-symbol"><daymark-category-symbol [category]="categoryEntry(row.categoryId)" [size]="22" /></span>
                <p class="detail-merchant"><strong>{{ row.merchant }}</strong><span class="secondary">{{ date(row.date, true) }}</span></p>
              </div>
              <p class="detail-amount"><span class="transaction-amount amount" [class.inflow]="row.amount > 0">{{ money(row.amount, true, row.currency) }}</span></p>
              <label class="review-category" [class.unset]="!row.categoryId"><span>Category</span>
                <daymark-select>
                  <select [disabled]="resource.saving() || recategorizing()" (change)="recategorize(row.id, $any($event.target).value)">
                    <option value="" [selected]="!row.categoryId">Uncategorized</option>
                    @for (entry of store.categoryChoices(); track entry.id) {
                      <option [value]="entry.id" [selected]="entry.id === row.categoryId">{{ categoryName(entry.id) }}</option>
                    }
                  </select>
                </daymark-select>
              </label>
              <daymark-transaction-editor [row]="row" (changed)="updated()" />
              <a class="text-action" routerLink="/transactions" [queryParams]="{selected: row.id, month: row.date.slice(0, 7)}">Open in Transactions <svg lucideIcon="arrow-right"></svg></a>
            </aside>
          }
        </div>
        @if (data.unusual?.length) {
          <section class="panel workflow-panel" aria-labelledby="unusual-activity" style="margin-block-start: var(--panel-gap)">
            <header class="panel-heading"><h2 id="unusual-activity">Unusual activity</h2></header>
            <ul class="recurring-series">
              @for (row of data.unusual; track row.id) {
                <li>
                  <span class="account-name">
                    <a class="text-action" routerLink="/transactions" [queryParams]="{selected: row.id}">{{ row.merchant }}</a>
                    <small>{{ date(row.date) }} · {{ row.reasons.join(' · ') }}
                      @if (row.duplicateOf) {
                        · <a class="text-action" routerLink="/transactions" [queryParams]="{selected: row.duplicateOf}">Earlier charge</a>
                      }
                    </small>
                  </span>
                  <strong class="amount">{{ money(row.amount, true, row.currency) }}</strong>
                </li>
              }
            </ul>
          </section>
        }
      }
    }
  `,
})
export default class Review {
  readonly store = inject(PreviewStore);
  readonly resource = new WorkflowResource<Queue>(this.store, () => '/review');
  readonly selected = signal<ReadonlySet<string>>(new Set());
  readonly current = signal<string | null>(null);
  readonly item = computed(() => this.resource.data()?.rows.find(row => row.id === this.current()));
  readonly allSelected = computed(() => {
    const rows = this.resource.data()?.rows ?? [];
    return rows.length > 0 && rows.every(row => this.selected().has(row.id));
  });
  readonly date = dateLabel;
  readonly money = money;

  constructor() {
    effect(() => {
      this.store.activeId();
      this.selected.set(new Set());
      this.current.set(null);
      this.resource.status.set('');
      if (this.store.isOwner()) untracked(() => void this.resource.load());
    });
  }

  readonly recategorizing = signal(false);

  categoryName(id: string): string { return categoryLabel(this.store.profile().categories, id); }
  categoryEntry(id: string | null) { return this.store.profile().categories.find(entry => entry.id === id); }

  async recategorize(id: string, value: string): Promise<void> {
    if (this.recategorizing()) return;
    this.recategorizing.set(true);
    this.resource.error.set('');
    try {
      const message = await this.store.setCategory(id, value || null, false);
      if (message === 'Category updated.') {
        this.resource.status.set(message);
        await this.updated();
      } else if (message) this.resource.error.set(message);
    } finally { this.recategorizing.set(false); }
  }

  select(id: string, checked: boolean): void {
    this.selected.update(old => {
      const next = new Set(old);
      if (checked) next.add(id);
      else next.delete(id);
      return next;
    });
  }

  selectAll(checked: boolean): void {
    this.selected.set(new Set(checked ? (this.resource.data()?.rows ?? []).map(row => row.id) : []));
  }

  categorize(id: string): void {
    if (!id) { this.resource.error.set('Choose a category for the selected transactions.'); return; }
    void this.bulk({category_id: id === 'uncategorized' ? null : id}, 'Categories updated.');
  }

  async bulk(changes: Record<string, string | null>, message: string): Promise<void> {
    const ids = [...this.selected()];
    if (!ids.length) return;
    if (await this.resource.save('PATCH', '/review', {...changes, ids}, message)) {
      this.selected.set(new Set());
      await this.store.refresh();
    }
  }

  async updated(): Promise<void> {
    this.selected.set(new Set());
    await this.store.refresh();
    await this.resource.load();
  }
}
