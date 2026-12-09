import { FormSelect } from './form-select';
import { Component, computed, effect, inject, input, output, signal } from '@angular/core';
import { categoryLabel, money, type Category, type Transaction } from './finance';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { errorText, minor } from './workflow-tools';

type LedgerRow = Omit<Transaction, 'icon'>;
interface Part { key: number; categoryId: string; amount: string }

@Component({
  selector: 'daymark-transaction-editor',
  imports: [FormSelect, Icon],
  template: `
    <section class="receipt-editor">
      @if (row().tags?.length) {
        <ul class="inline-tags" aria-label="Transaction tags">@for (tag of row().tags; track tag) { <li>{{ tag }}</li> }</ul>
      }
      @if (row().splits?.length) {
        <ul class="workflow-list split-summary" aria-label="Split transactions">
          @for (part of row().splits; track $index) {
            <li><span>{{ categoryName(part.categoryId) }}</span><span class="amount">{{ money(part.amount, true, row().currency) }}</span></li>
          }
        </ul>
      }
      @if (store.isOwner()) {
        <div class="detail-actions">
          <button class="button" type="button" title="Edit merchant and tags" (click)="toggle('details')">
            <svg lucideIcon="edit"></svg>{{ editing() === 'details' ? 'Cancel editing' : 'Edit details' }}</button>
          @if (row().categorySource !== 'refund') {
            <button class="button" type="button" (click)="toggle('splits')">
              <svg lucideIcon="split"></svg>{{ editing() === 'splits' ? 'Cancel split' : row().splits?.length ? 'Edit split' : 'Split' }}</button>
          }
          <button class="button review-toggle" type="button" [disabled]="saving()" (click)="setReview()">
            <svg lucideIcon="flag"></svg>{{ row().reviewStatus === 'needs_review' ? 'Mark reviewed' : 'Flag for review' }}</button>
        </div>
        @if (editing() === 'details') {
          <form class="form-stack workflow-form" data-defer-pwa-update (submit)="saveDetails($event, merchant.value, tags.value)">
            <label class="workflow-field">Merchant name <input #merchant maxlength="120" [value]="row().merchant"></label>
            @if (row().merchantOverride) {
              <p class="secondary field-note"><span>Original merchant: {{ row().originalMerchant }}</span>
                <button type="button" class="text-action" [disabled]="saving()" (click)="saveDetails($event, '', tags.value)">Restore</button></p>
            }
            <label class="workflow-field">Tags <input #tags [value]="(row().tags ?? []).join(', ')">
              <small>Separate tags with commas</small></label>
            <div class="form-buttons">
              <button class="button primary" type="submit" [disabled]="saving()">Save details</button>
              <button class="button" type="button" [disabled]="saving()" (click)="editing.set(null)">Cancel</button>
            </div>
          </form>
        }
        @if (row().categorySource !== 'refund' && editing() === 'splits') {
          <form #splitForm class="form-stack workflow-form" data-defer-pwa-update (submit)="saveSplits($event, splitForm)" (input)="recount(splitForm)">
            <p class="secondary">Split {{ money(row().amount, true, row().currency) }} between categories. Enter each portion as a positive amount.</p>
            @for (part of parts(); track part.key; let i = $index) {
              <div class="split-part">
                <label class="workflow-field">Category {{ i + 1 }}
                  <daymark-select>
                    <select required [attr.name]="'category-' + part.key" [attr.aria-label]="'Split category ' + (i + 1)">
                      <option value="" [attr.selected]="part.categoryId ? null : ''">Choose category</option>
                      @for (category of splitCategories(); track category.id) {
                        <option [value]="category.id" [attr.selected]="category.id === part.categoryId ? '' : null">{{ categoryName(category.id) }}</option>
                      }
                    </select>
                  </daymark-select>
                </label>
                <label class="workflow-field">Amount <input required inputmode="decimal" [attr.name]="'amount-' + part.key" [attr.aria-label]="'Split amount ' + (i + 1)" [value]="part.amount"></label>
                @if (parts().length > 2) {
                  <button class="icon-button" type="button" [attr.aria-label]="'Remove part ' + (i + 1)" (click)="drop(part.key, splitForm)"><svg lucideIcon="x"></svg></button>
                }
              </div>
            }
            <button class="text-action" type="button" [disabled]="parts().length >= 20" (click)="add(splitForm)"><svg lucideIcon="plus"></svg>Add part</button>
            @let total = absolute(row().amount);
            <div class="split-balance" [class.done]="assigned() === total" role="status">
              <p><strong>{{ assigned() === total ? 'Fully assigned' : assigned() > total
                ? money(assigned() - total, false, row().currency) + ' over' : money(total - assigned(), false, row().currency) + ' left to assign' }}</strong>
                <span>{{ money(assigned(), false, row().currency) }} of {{ money(total, false, row().currency) }}</span></p>
              <div class="split-meter" aria-hidden="true"><span [style.inline-size.%]="total ? min(100, assigned() / total * 100) : 0"></span></div>
            </div>
            <div class="form-buttons">
              <button class="button primary" type="submit" [disabled]="saving() || assigned() !== total">Save split</button>
              <button class="button" type="button" [disabled]="saving()" (click)="editing.set(null)">Cancel</button>
            </div>
            @if (row().splits?.length) {
              <button class="text-action danger-action" type="button" [disabled]="saving()" (click)="unsplit()">Remove split</button>
            }
          </form>
        }
        @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
      }
    </section>
  `,
})
export class TransactionEditor {
  readonly store = inject(PreviewStore);
  readonly row = input.required<LedgerRow>();
  readonly changed = output<LedgerRow>();
  readonly editing = signal<'details' | 'splits' | null>(null);
  readonly saving = signal(false);
  readonly error = signal('');
  readonly parts = signal<Part[]>([]);
  readonly splitCategories = signal<Category[]>([]);
  readonly money = money;
  readonly absolute = Math.abs;
  readonly min = Math.min;
  /** Sum of the split amounts typed so far, in minor units. Unreadable amounts count as zero. */
  readonly assigned = signal(0);
  private readonly identity = computed(() => this.store.activeId() + '/' + this.row().id);
  private nextKey = 0;

  constructor() {
    effect(() => {
      this.identity();
      this.editing.set(null);
      this.error.set('');
    });
  }

  categoryName(id: string): string { return categoryLabel(this.store.profile().categories, id); }

  toggle(mode: 'details' | 'splits'): void {
    this.error.set('');
    if (this.editing() === mode) { this.editing.set(null); return; }
    if (mode === 'splits') {
      this.splitCategories.set(this.store.categoryChoices());
      this.parts.set(this.row().splits?.map(part => ({key: this.nextKey++, categoryId: part.categoryId,
        amount: (Math.abs(part.amount) / 100).toFixed(2)})) ?? []);
      while (this.parts().length < 2) this.add();
      this.recount();
    }
    this.editing.set(mode);
  }

  private values(form: HTMLFormElement): Part[] {
    const values = new FormData(form);
    return this.parts().map(part => ({key: part.key, categoryId: String(values.get('category-' + part.key) ?? ''),
      amount: String(values.get('amount-' + part.key) ?? '')}));
  }

  recount(form?: HTMLFormElement): void {
    this.assigned.set((form ? this.values(form) : this.parts()).reduce((sum, part) => {
      try { return sum + Math.max(0, minor(part.amount)); } catch { return sum; }
    }, 0));
  }

  add(form?: HTMLFormElement): void {
    const parts = form ? this.values(form) : this.parts();
    this.parts.set([...parts, {key: this.nextKey++, categoryId: '', amount: ''}]);
  }

  drop(key: number, form: HTMLFormElement): void {
    this.parts.set(this.values(form).filter(part => part.key !== key));
    this.recount();
  }

  private async write<T>(method: string, path: string, body: unknown, result: (value: T) => LedgerRow): Promise<void> {
    const profile = this.store.activeId();
    const id = this.row().id;
    if (this.saving()) return;
    this.saving.set(true);
    this.error.set('');
    try {
      const value = await this.store.api.profile<T>(profile, method, path, body);
      if (id === this.row().id && profile === this.store.activeId()) {
        this.editing.set(null);
        this.changed.emit(result(value));
      }
    } catch (error) {
      this.error.set(errorText(error));
    } finally {
      this.saving.set(false);
    }
  }

  async saveDetails(event: Event, name: string, tags: string): Promise<void> {
    event.preventDefault();
    const row = this.row();
    const merchant = name.trim() === (row.originalMerchant ?? row.merchant) ? null : name;
    await this.write<{rows: LedgerRow[]}>('PATCH', '/review',
      {ids: [row.id], merchant, tags: tags.split(',').map(tag => tag.trim()).filter(Boolean)}, value => value.rows[0]);
  }

  async setReview(): Promise<void> {
    const row = this.row();
    await this.write<{rows: LedgerRow[]}>('PATCH', '/review',
      {ids: [row.id], review_status: row.reviewStatus === 'needs_review' ? 'reviewed' : 'needs_review'}, value => value.rows[0]);
  }

  async saveSplits(event: Event, form: HTMLFormElement): Promise<void> {
    event.preventDefault();
    try {
      const sign = Math.sign(this.row().amount);
      const parts = this.values(form).map(part => ({category_id: part.categoryId, amount: sign * minor(part.amount)}));
      if (parts.some(part => !part.category_id)) throw new Error('Choose a category for each part.');
      if (parts.some(part => part.amount === 0 || Math.sign(part.amount) !== sign) ||
          parts.reduce((sum, part) => sum + part.amount, 0) !== this.row().amount) {
        throw new Error('Split amounts must be positive portions that add up to the transaction total.');
      }
      await this.write<LedgerRow>('PUT', '/transactions/' + this.row().id + '/splits', {parts}, value => value);
    } catch (error) { this.error.set(errorText(error)); }
  }

  async unsplit(): Promise<void> {
    await this.write<LedgerRow>('PUT', '/transactions/' + this.row().id + '/splits', {parts: []}, value => value);
  }
}
