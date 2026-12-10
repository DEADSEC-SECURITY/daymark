import { FormSelect } from './form-select';
import { Component, computed, inject, output, signal } from '@angular/core';
import { dateLabel, money } from './finance';
import { PreviewStore } from './preview-store';
import { Modal } from './ui';

type Kind = 'transactions' | 'balances';
type Status = 'ready' | 'possible' | 'duplicate' | 'conflict' | 'invalid' | 'unmapped';
interface PreviewRow {
  row: number;
  status: Status;
  reason: string;
  date?: string;
  amount?: number;
  currency?: string;
  merchant?: string;
  account?: string;
  matches?: { id: string; merchant: string; pending: boolean; source: 'monarch' | 'bank' }[];
  unmappedCategory?: string;
  existingBalance?: number;
  existingCurrency?: string;
}
interface Preview {
  accounts: string[];
  rows: PreviewRow[];
  counts: Record<Status, number>;
  previewToken: string;
}
interface ImportResult { imported: number; skipped: number }

@Component({
  selector: 'daymark-monarch-import',
  imports: [FormSelect, Modal],
  template: `
    <daymark-modal title="Import history" [wide]="true" [context]="store.profile().name + ' · Finance profile'" (dismissed)="!busy() && closed.emit()">
      <div class="monarch-import">
        <div class="monarch-body">
          <div class="monarch-setup workflow-form">
            <p class="secondary">Use a Monarch or bank CSV, or a bank or credit-card OFX file. Match accounts and review overlaps before importing.</p>
            <div class="workflow-field"><span id="import-type">Import type</span>
              <div class="segments direction-switch" role="group" aria-labelledby="import-type">
                <button type="button" [attr.aria-pressed]="kind() === 'transactions'" [disabled]="busy()" (click)="changeType('transactions')">Transactions</button>
                <button type="button" [attr.aria-pressed]="kind() === 'balances'" [disabled]="busy() || fileFormat() === 'ofx'" (click)="changeType('balances')">Balance history</button>
              </div>
            </div>
            <label class="workflow-field">Monarch CSV
              <input type="file" [accept]="kind() === 'balances' ? '.csv,text/csv' : '.csv,.ofx,.qfx,text/csv'" [disabled]="busy()" (change)="loadFile($event)">
            </label>
            @if (sources().length) {
              <section class="workflow-form" aria-labelledby="import-mapping">
                <h3 id="import-mapping">Match accounts</h3>
                @for (source of sources(); track source) {
                  <label class="workflow-field">
                    <span class="monarch-source">{{ source || 'Account for this file' }}
                      @if (!mapping().get(source)) { <span class="pill notice">Not matched</span> }</span>
                    <daymark-select>
                      <select #target [value]="mapping().get(source) ?? ''" [disabled]="busy()"
                          (change)="mapAccount(source, target.value)">
                        <option value="">Choose a Daymark account</option>
                        @for (account of store.profile().accounts; track account.id) {
                          @if (account.kind !== 'car') {
                            <option [value]="account.id">{{ account.name }}@if (account.mask) { · ••{{ account.mask }} } · {{ account.institution }}</option>
                          }
                        }
                      </select>
                    </daymark-select>
                  </label>
                }
              </section>
            }
          </div>
          <section class="monarch-review" aria-labelledby="import-review">
            <header class="panel-heading">
              <h3 id="import-review">Import preview</h3>
              @if (review(); as preview) {
                <span class="secondary">{{ preview.counts.ready }} ready · {{ preview.counts.possible }} {{ preview.counts.possible === 1 ? 'possible duplicate' : 'possible duplicates' }} ·
                  {{ preview.counts.duplicate + preview.counts.conflict + preview.counts.invalid }} skipped</span>
              }
            </header>
            @if (review(); as preview) {
              <div class="segments" role="group" aria-label="Rows to show">
                <button type="button" [attr.aria-pressed]="filter() === 'all'" (click)="setFilter('all')">All rows</button>
                <button type="button" [attr.aria-pressed]="filter() === 'possible'" (click)="setFilter('possible')">Possible duplicates</button>
                <button type="button" [attr.aria-pressed]="filter() === 'skipped'" (click)="setFilter('skipped')">Skipped rows</button>
              </div>
              @if (preview.counts.possible) {
                <p class="secondary">Possible duplicates are skipped unless you select them. Only include a match when it is a separate charge.</p>
              }
              <ul class="import-rows">
                @for (row of pageRows(); track row.row) {
                  <li [class.possible]="row.status === 'possible'" [class.skipped]="row.status !== 'ready' && row.status !== 'possible'">
                    @if (row.status === 'possible') {
                      <input type="checkbox" [value]="row.row" [checked]="included().has(row.row)" [disabled]="busy()"
                        [attr.aria-label]="'Include row ' + row.row" (change)="toggle(row.row, $event)">
                    }
                    <span class="account-name">
                      <strong>{{ row.merchant || (row.date ? dateLabel(row.date, true) : 'Row ' + row.row) }}</strong>
                      <small>Row {{ row.row }}@if (row.date && row.merchant) { · {{ dateLabel(row.date, true) }} }@if (row.account) { · {{ row.account }} }</small>
                      @if (row.status !== 'ready') { <small class="import-reason">{{ row.reason }}</small> }
                      @if (row.unmappedCategory) {
                        <small>No unique Daymark category named {{ row.unmappedCategory }}. The original category is retained.</small>
                      }
                      @if (row.existingBalance !== undefined && row.status === 'conflict') {
                        <small>Existing balance {{ money(row.existingBalance, false, row.existingCurrency) }}</small>
                      }
                      @for (match of row.matches; track match.id) {
                        <small>{{ match.source === 'monarch' ? 'Earlier import' : 'Bank match' }} · {{ match.merchant }}{{ match.pending ? ' · Pending' : '' }}</small>
                      }
                    </span>
                    <span class="pill" [class.done]="row.status === 'ready'" [class.notice]="row.status === 'possible'">{{ labels[row.status] }}</span>
                    @if (row.amount !== undefined) { <span class="amount">{{ money(row.amount, kind() === 'transactions', row.currency) }}</span> }
                  </li>
                } @empty { <li class="empty">No rows in this view.</li> }
              </ul>
              @if (filtered().length > pageSize) {
                <div class="panel-heading import-pagination">
                  <button class="button" type="button" [disabled]="page() === 0" (click)="page.update(previousPage)">Previous</button>
                  <span class="secondary">Page {{ page() + 1 }} of {{ pageCount() }}</span>
                  <button class="button" type="button" [disabled]="page() + 1 >= pageCount()" (click)="page.update(nextPage)">Next</button>
                </div>
              }
            } @else {
              <p class="monarch-placeholder secondary">Choose a file and match its accounts, then preview the import. Rows you can review will appear here.</p>
            }
          </section>
        </div>
        <footer class="modal-footer">
          @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
          @if (busy()) { <p class="secondary" role="status">Working on the import…</p> }
          <div class="modal-actions">
            <button class="button modal-secondary" type="button" (click)="closed.emit()" [disabled]="busy()">Cancel</button>
            @if (review()) {
              <button class="button" type="button" (click)="getPreview()" [disabled]="busy()">Refresh preview</button>
              <button class="button primary" type="button" (click)="save()" [disabled]="busy() || !willImport()">
                Import {{ willImport() }} {{ willImport() === 1 ? 'row' : 'rows' }}
              </button>
            } @else {
              <button class="button primary" type="button" (click)="getPreview()" [disabled]="busy() || !canPreview()">Preview import</button>
            }
          </div>
        </footer>
      </div>
    </daymark-modal>
  `,
})
export class MonarchImport {
  readonly store = inject(PreviewStore);
  private readonly profile = this.store.activeId();
  readonly closed = output<void>();
  readonly imported = output<ImportResult>();
  readonly kind = signal<Kind>('transactions');
  readonly fileFormat = signal<'csv' | 'ofx'>('csv');
  readonly csv = signal('');
  readonly sources = signal<string[]>([]);
  readonly mapping = signal(new Map<string, string>());
  readonly review = signal<Preview | null>(null);
  readonly busy = signal(false);
  readonly error = signal('');
  readonly included = signal(new Set<number>());
  readonly page = signal(0);
  readonly pageSize = 15;
  readonly filter = signal('all');
  readonly dateLabel = dateLabel;
  readonly money = money;
  readonly labels: Record<Status, string> = {
    ready: 'Ready', possible: 'Possible duplicate', duplicate: 'Duplicate',
    conflict: 'Conflict', invalid: 'Invalid', unmapped: 'Unmapped',
  };
  readonly canPreview = computed(() => !!this.csv() && this.sources().every(source => this.mapping().has(source)));
  readonly willImport = computed(() => (this.review()?.counts.ready ?? 0) + this.included().size);
  readonly filtered = computed(() => (this.review()?.rows ?? []).filter(row => this.filter() === 'all'
    || (this.filter() === 'possible' ? row.status === 'possible' : ['conflict', 'duplicate', 'invalid'].includes(row.status))));
  readonly pageCount = computed(() => Math.ceil(this.filtered().length / this.pageSize));
  readonly pageRows = computed(() => this.filtered().slice(this.page() * this.pageSize, (this.page() + 1) * this.pageSize));
  readonly previousPage = (page: number) => page - 1;
  readonly nextPage = (page: number) => page + 1;

  changeType(value: string): void {
    this.kind.set(value === 'balances' ? 'balances' : 'transactions');
    this.sources.set([]);
    this.mapping.set(new Map());
    this.resetReview();
    if (this.csv()) void this.getPreview();
  }

  async loadFile(event: Event): Promise<void> {
    const field = event.target as HTMLInputElement;
    const file = field.files?.[0];
    this.csv.set('');
    this.fileFormat.set('csv');
    this.sources.set([]);
    this.mapping.set(new Map());
    this.resetReview();
    if (!file) return;
    if (file.size > 2 * 1024 * 1024) {
      this.error.set('Choose a file under 2 MB.');
      field.value = '';
      return;
    }
    try {
      if (/\.(ofx|qfx)$/i.test(file.name)) {
        this.fileFormat.set('ofx');
        this.kind.set('transactions');
      }
      this.csv.set(await file.text());
      if (!this.csv().trim()) throw new Error('Choose a file with at least one data row.');
      await this.getPreview();
    } catch (error) {
      this.error.set(error instanceof Error ? error.message : 'Unable to read this file.');
    }
  }

  mapAccount(source: string, account: string): void {
    const mapping = new Map(this.mapping());
    if (account) mapping.set(source, account);
    else mapping.delete(source);
    this.mapping.set(mapping);
    this.resetReview();
  }

  setFilter(value: string): void {
    this.filter.set(value);
    this.page.set(0);
  }

  toggle(row: number, event: Event): void {
    const selected = new Set(this.included());
    if ((event.target as HTMLInputElement).checked) selected.add(row);
    else selected.delete(row);
    this.included.set(selected);
  }

  private resetReview(): void {
    this.review.set(null);
    this.included.set(new Set());
    this.setFilter('all');
    this.error.set('');
  }

  private body() {
    return { kind: this.kind(), format: this.fileFormat(), csv: this.csv(), accounts: Object.fromEntries(this.mapping()) };
  }

  async getPreview(): Promise<void> {
    this.resetReview();
    this.busy.set(true);
    try {
      const result = await this.store.api.profile<Preview>(this.profile, 'POST', '/imports/monarch/preview', this.body());
      this.sources.set(result.accounts);
      if (!result.counts.unmapped) this.review.set(result);
    } catch (error) {
      this.error.set(error instanceof Error ? error.message : 'Unable to preview the import.');
    } finally {
      this.busy.set(false);
    }
  }

  async save(): Promise<void> {
    const preview = this.review();
    if (!preview || !this.willImport() || this.busy()) return;
    this.error.set('');
    this.busy.set(true);
    try {
      const result = await this.store.api.profile<ImportResult>(this.profile, 'POST', '/imports/monarch/commit', {
        ...this.body(), preview_token: preview.previewToken, include_possible: [...this.included()],
      });
      if (this.store.activeId() === this.profile) {
        await this.store.refresh();
        this.imported.emit(result);
      }
    } catch (error) {
      this.error.set(error instanceof Error ? error.message : 'Unable to import this file.');
    } finally {
      this.busy.set(false);
    }
  }
}
