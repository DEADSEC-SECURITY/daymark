import { FormSelect } from './form-select';
import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';
import { categoryLabel, dateLabel, money, type Transaction } from './finance';
import { PreviewStore } from './preview-store';
import { TransactionEditor } from './transaction-editor';
import { PageTitle } from './ui';
import { WorkflowResource } from './workflow-tools';

type LedgerRow = Omit<Transaction, 'icon'>;
interface Queue { count: number; rows: LedgerRow[] }

@Component({
  selector: 'daymark-review',
  imports: [FormSelect, PageTitle, TransactionEditor, RouterLink],
  template: `
    <daymark-page-title title="Transaction review"
      [context]="resource.data() ? resource.data()!.count + ' to review' : ''">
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
            <div class="workflow-toolbar">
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
                  <button class="button primary" type="button" [disabled]="resource.saving()" (click)="bulk({review_status: 'reviewed'}, 'Marked reviewed.')">Mark reviewed</button>
                </div>
              }
            </div>
            <ul class="workflow-list review-list">
              @for (row of data.rows; track row.id) {
                <li [class.active-row]="row.id === current()">
                  <input type="checkbox" [attr.aria-label]="'Select ' + row.merchant + ' on ' + date(row.date)"
                    [checked]="selected().has(row.id)" (change)="select(row.id, $any($event.target).checked)">
                  <button class="review-item" type="button" [attr.aria-expanded]="row.id === current()" (click)="current.set(row.id)">
                    <span><strong>{{ row.merchant }}</strong><small>{{ date(row.date) }} · {{ row.categoryId ? categoryName(row.categoryId) : 'Uncategorized' }}</small></span>
                    <span class="amount" [class.inflow]="row.amount > 0">{{ money(row.amount, true, row.currency) }}</span>
                  </button>
                </li>
              } @empty { <li class="empty">You’re caught up. Flag any transaction to send it here.</li> }
            </ul>
            @if (data.count > data.rows.length) { <p class="secondary">Showing {{ data.rows.length }} of {{ data.count }}. More transactions appear as you review these.</p> }
          </section>
          @if (item(); as row) {
            <aside class="panel workflow-panel review-detail">
              <header class="panel-heading"><h2>{{ row.merchant }}</h2><button class="text-action" type="button" (click)="current.set(null)">Close</button></header>
              <p class="secondary">{{ date(row.date, true) }} · {{ money(row.amount, true, row.currency) }}</p>
              <p class="secondary">{{ row.categoryId ? categoryName(row.categoryId) : 'Uncategorized' }}</p>
              <daymark-transaction-editor [row]="row" (changed)="updated()" />
              <a class="text-action" routerLink="/transactions" [queryParams]="{selected: row.id, month: row.date.slice(0, 7)}">Open in Transactions</a>
            </aside>
          }
        </div>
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

  categoryName(id: string): string { return categoryLabel(this.store.profile().categories, id); }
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
