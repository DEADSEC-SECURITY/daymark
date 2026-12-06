import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';
import { categoryLabel, money } from './finance';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { Modal, PageTitle } from './ui';
import { dateKey, dayLabel, errorText, WorkflowResource } from './workflow-tools';

type Group = 'category' | 'account' | 'merchant';
interface Filters { start: string; end: string; currency: string; account_id: string | null; category_id: string | null; merchant: string; group: Group }
interface Totals { income: number; spending: number; net: number }
interface ReportRow extends Totals { key: string | null }
interface Report { current: Totals; previous: Totals & {start: string; end: string};
  rows: ReportRow[]; trend: (Totals & {month: string})[]; currencies: string[] }
interface Saved { id: string; name: string; filters: Filters }

@Component({
  selector: 'daymark-reports',
  imports: [Icon, Modal, PageTitle, RouterLink],
  template: `
    <daymark-page-title title="Reports">
      @if (report() && store.isOwner()) {
        <button class="button primary" type="button" (click)="openSave()"><svg lucideIcon="plus"></svg>Save report</button>
      }
    </daymark-page-title>
    @if (!store.live) {
      <section class="panel workflow-panel"><p class="empty">Sign in to build and save a report from your posted transactions.</p></section>
    } @else {
      <div class="report-workspace">
        <section class="panel workflow-panel report-main">
          <form class="workflow-form" (submit)="run($event)">
            <div class="report-filters">
              <label class="workflow-field">From <input type="date" required [value]="filters().start" (change)="update({start: $any($event.target).value})"></label>
              <label class="workflow-field">Through <input type="date" required [value]="filters().end" (change)="update({end: $any($event.target).value})"></label>
              <label class="workflow-field">Currency <select [value]="filters().currency" (change)="update({currency: $any($event.target).value})">
                @for (code of currencies(); track code) { <option [value]="code">{{ code }}</option> }
              </select></label>
              <label class="workflow-field">Group by <select [value]="filters().group" (change)="update({group: $any($event.target).value})">
                <option value="category">Category</option><option value="account">Account</option><option value="merchant">Merchant</option>
              </select></label>
              <label class="workflow-field">Account <select [value]="filters().account_id ?? ''" (change)="update({account_id: $any($event.target).value || null})">
                <option value="">All accounts</option>
                @for (account of store.profile().accounts; track account.id) { <option [value]="account.id">{{ account.name }}</option> }
              </select></label>
              <label class="workflow-field">Category <select [value]="filters().category_id ?? ''" (change)="update({category_id: $any($event.target).value || null})">
                <option value="">All categories</option><option value="uncategorized">Uncategorized</option>
                @for (category of store.profile().categories; track category.id) { <option [value]="category.id">{{ categoryName(category.id) }}</option> }
              </select></label>
              <label class="workflow-field">Merchant <input maxlength="250" [value]="filters().merchant" (input)="update({merchant: $any($event.target).value})"></label>
            </div>
            <div class="inline-actions">
              <button class="button" type="submit" [disabled]="loading()">Run report</button>
              @if (report() && changedFilters()) { <small>Run again to apply your filter changes.</small> }
            </div>
          </form>
          @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
          @if (loading()) { <p class="empty" role="status">Loading report…</p> }
          @if (report(); as data) {
            <div class="report-total-row">
              <div class="metric"><span>Income</span><strong>{{ figure(data.current.income) }}</strong></div>
              <div class="metric"><span>Spending</span><strong>{{ figure(data.current.spending) }}</strong></div>
              <div class="metric"><span>Net</span><strong>{{ figure(data.current.net) }}</strong></div>
            </div>
            <p class="secondary">Previous period {{ date(data.previous.start) }} – {{ date(data.previous.end) }} ·
              {{ figure(data.previous.spending) }} spent · {{ figure(data.current.spending - data.previous.spending, true) }} change</p>
            @if (data.trend.length > 1) {
              <ul class="report-trend" aria-label="Spending by month">
                @for (row of data.trend; track row.month) {
                  <li><a [routerLink]="['/transactions']" [queryParams]="monthLink(row.month)"
                    [attr.aria-label]="monthLabel(row.month) + ' spending ' + figure(row.spending)">
                    <span class="report-plot"><i [style.height.%]="height(row.spending)"></i></span><small>{{ monthLabel(row.month) }}</small>
                  </a></li>
                }
              </ul>
            }
            <h2 class="report-detail-title">Breakdown</h2>
            @if (data.rows.length) {
              <div class="planning-table-wrap">
                <table class="planning-table">
                  <thead><tr><th scope="col">{{ groupLabel() }}</th><th scope="col">Income</th><th scope="col">Spending</th></tr></thead>
                  <tbody>
                    @for (row of data.rows; track row.key) {
                      <tr><th scope="row"><a class="text-action" routerLink="/transactions" [queryParams]="drill(row.key)">{{ rowLabel(row.key) }}</a>
                        <div class="report-row-line" aria-hidden="true"><i [style.width.%]="rowWidth(row.spending)"></i></div>
                      </th><td>{{ figure(row.income) }}</td><td>{{ figure(row.spending) }}</td></tr>
                    }
                  </tbody>
                </table>
              </div>
            } @else { <p class="empty">No posted transactions match these filters.</p> }
          }
        </section>
        <aside class="panel workflow-panel">
          <h2>Saved reports</h2>
          @if (saved.error()) { <p class="form-error" role="alert">{{ saved.error() }}</p> }
          @if (saved.status()) { <p class="change-status" role="status">{{ saved.status() }}</p> }
          <ul class="workflow-list saved-list">
            @for (item of saved.data() ?? []; track item.id) {
              <li [class.active-row]="selected() === item.id">
                <button class="report-open" type="button" (click)="open(item)"><strong>{{ item.name }}</strong>
                  <small>{{ date(item.filters.start) }} – {{ date(item.filters.end) }}</small></button>
                @if (store.isOwner()) {
                  <button class="icon-button" type="button" [attr.aria-label]="'Manage ' + item.name" (click)="manage(item)"><svg lucideIcon="edit"></svg></button>
                }
              </li>
            } @empty { <li class="empty">Saved filters appear here.</li> }
          </ul>
        </aside>
      </div>
    }
    @if (editor(); as draft) {
      <daymark-modal [title]="draft.id ? 'Manage saved report' : 'Save report'" (dismissed)="editor.set(null)">
        <form class="form-stack workflow-form" (submit)="save($event, draft, name.value, false)">
          <label class="workflow-field">Report name<input #name required maxlength="100" [value]="draft.name"></label>
          @if (saved.error()) { <p class="form-error" role="alert">{{ saved.error() }}</p> }
          <div class="modal-actions">
            @if (draft.id) {
              @if (confirmRemove()) { <button class="button danger" type="button" [disabled]="saved.saving()" (click)="remove(draft)">Confirm removal</button> }
              @else { <button class="text-action" type="button" (click)="confirmRemove.set(true)">Remove report</button> }
              <button class="button" type="button" [disabled]="saved.saving()" (click)="save($event, draft, name.value, true)">Save a copy</button>
            }
            <button class="button primary" type="submit" [disabled]="saved.saving()">Save report</button>
          </div>
        </form>
      </daymark-modal>
    }
  `,
})
export default class Reports {
  readonly store = inject(PreviewStore);
  readonly initial: Filters = {start: dateKey().slice(0, 7) + '-01', end: dateKey(),
    currency: this.store.profile().accounts.find(account => account.currency)?.currency ?? 'USD',
    account_id: null, category_id: null, merchant: '', group: 'category'};
  readonly filters = signal(this.initial);
  readonly date = dayLabel;
  readonly selected = signal<string | null>(null);
  readonly editor = signal<Saved | null>(null);
  readonly confirmRemove = signal(false);
  readonly saved = new WorkflowResource<Saved[]>(this.store, () => '/saved-reports');
  private readonly answer = signal<{profile: string; filters: Filters; value: Report} | null>(null);
  readonly report = computed(() => {
    const current = this.answer();
    return current?.profile === this.store.activeId() ? current.value : null;
  });
  readonly changedFilters = computed(() => JSON.stringify(this.filters()) !== JSON.stringify(this.answer()?.filters));
  readonly loading = signal(false);
  readonly error = signal('');
  private revision = 0;
  readonly currencies = computed(() => [...new Set([this.filters().currency, ...(this.report()?.currencies ?? []),
    ...this.store.profile().accounts.map(account => account.currency ?? 'USD')])].sort());

  constructor() {
    effect(() => {
      this.store.activeId();
      this.answer.set(null);
      this.editor.set(null);
      this.selected.set(null);
      this.filters.set(this.initial);
      untracked(() => { void this.saved.load(); void this.run(); });
    });
  }

  update(change: Partial<Filters>): void { this.filters.update(value => ({...value, ...change})); }
  categoryName(id: string): string { return categoryLabel(this.store.profile().categories, id); }
  groupLabel(): string { return {category: 'Category', account: 'Account', merchant: 'Merchant'}[this.answer()?.filters.group ?? 'category']; }
  monthLabel(month: string): string { return dayLabel(month + '-01', {month: 'short', year: '2-digit'}); }
  figure(value: number, signed = false): string { return money(value, signed, this.answer()?.filters.currency); }
  height(amount: number): number {
    return Math.max(0, amount) * 100 / Math.max(1, ...(this.report()?.trend ?? []).map(row => row.spending));
  }
  rowWidth(amount: number): number {
    return Math.max(0, amount) * 100 / Math.max(1, ...(this.report()?.rows ?? []).map(row => row.spending));
  }

  async run(event?: Event): Promise<void> {
    event?.preventDefault();
    const profile = this.store.activeId();
    if (!this.store.live || !profile) return;
    const filters = {...this.filters()};
    const request = ++this.revision;
    this.loading.set(true);
    this.error.set('');
    try {
      const value = await this.store.api.profile<Report>(profile, 'POST', '/reports/query', filters);
      if (request === this.revision && profile === this.store.activeId()) this.answer.set({profile, filters, value});
    } catch (error) {
      if (request === this.revision && profile === this.store.activeId()) this.error.set(errorText(error));
    } finally {
      if (request === this.revision) this.loading.set(false);
    }
  }

  drill(key?: string | null): Record<string, string | null> {
    const filters = this.answer()?.filters ?? this.filters();
    return {start: filters.start, end: filters.end, currency: filters.currency, merchant: filters.merchant || null,
      category: key !== undefined && filters.group === 'category' ? (key ?? 'uncategorized') : filters.category_id,
      account: key && filters.group === 'account' ? key : filters.account_id,
      exact_merchant: key && filters.group === 'merchant' ? key : null};
  }

  monthLink(month: string): Record<string, string | null> {
    const filters = this.drill();
    const first = month + '-01';
    const [year, number] = month.split('-').map(Number);
    const last = dateKey(new Date(year, number, 0));
    return {...filters, start: filters.start && filters.start > first ? filters.start : first,
      end: filters.end && filters.end < last ? filters.end : last};
  }

  rowLabel(key: string | null): string {
    const group = this.answer()?.filters.group;
    if (group === 'merchant') return key ?? 'Unknown merchant';
    if (group === 'account') return this.store.profile().accounts.find(account => account.id === key)?.name ?? 'Account';
    return key ? this.categoryName(key) : 'Uncategorized';
  }

  open(report: Saved): void { this.selected.set(report.id); this.filters.set({...report.filters}); void this.run(); }

  openSave(): void {
    const filters = this.answer()?.filters;
    if (!filters) return;
    const existing = this.saved.data()?.find(item => item.id === this.selected());
    this.manage({id: existing?.id ?? '', name: existing?.name ?? '', filters});
  }

  manage(report: Saved): void { this.saved.error.set(''); this.confirmRemove.set(false); this.editor.set(report); }

  async save(event: Event, draft: Saved, name: string, copy: boolean): Promise<void> {
    event.preventDefault();
    const id = copy ? '' : draft.id;
    const ok = await this.saved.save(id ? 'PUT' : 'POST', '/saved-reports' + (id ? '/' + id : ''),
      {name, filters: draft.filters}, 'Report saved.');
    if (ok) this.editor.set(null);
  }

  async remove(draft: Saved): Promise<void> {
    if (await this.saved.save('DELETE', '/saved-reports/' + draft.id, undefined, 'Report removed.')) {
      if (this.selected() === draft.id) this.selected.set(null);
      this.editor.set(null);
    }
  }
}
