import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { dateLabel, money, type Transaction } from './finance';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { Modal } from './ui';
import { WorkflowResource, errorText, minor } from './workflow-tools';

interface RefundRow { id: string; merchant: string; date: string; amount: number; currency: string }
interface Candidate extends RefundRow { reason: 'exact' | 'amount' | 'merchant' | 'statement' }
interface ExistingCredit extends RefundRow { accountName: string; description: string }
interface CreditPage { rows: ExistingCredit[]; nextOffset: number | null }
interface Tracking {
  expected: number; returned: number; remaining: number; active: boolean;
  credits: (RefundRow & {linkedBy: 'automatic' | 'confirmed'})[]; candidates: Candidate[];
}
interface RefundStatus { eligible?: boolean; tracking?: Tracking | null; original?: RefundRow | null }

@Component({
  selector: 'daymark-transaction-refund',
  imports: [Icon, Modal],
  templateUrl: './transaction-refund.html',
  styles: `
    .refund-section { display: grid; gap: 10px; border-top: 1px solid var(--line); padding-block: 12px; margin-block-start: 12px; }
    .refund-header, .refund-item, .refund-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
    .refund-header, .refund-item { justify-content: space-between; }
    .refund-header h3, .refund-section p { margin: 0; }
    .refund-status { color: var(--muted); font-size: .85rem; }
    .refund-summary { display: flex; flex-wrap: wrap; gap: 10px 18px; margin: 0; }
    .refund-summary div { min-inline-size: 4.5rem; }
    .refund-summary dt { color: var(--muted); font-size: .8rem; }
    .refund-summary dd { margin: 2px 0 0; font-weight: 550; }
    .refund-item { border-top: 1px solid var(--line); padding-block-start: 9px; }
    .refund-item small { display: block; }
    .refund-actions .button { min-block-size: 40px; }
    .credit-list { display: grid; gap: 8px; }
    .credit-row { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: 8px 12px;
      padding: 10px 0; border-bottom: 1px solid var(--line); }
    .credit-row small { display: block; overflow-wrap: anywhere; }
    .credit-row strong { overflow-wrap: anywhere; }
    .credit-row .button { min-block-size: 44px; }
  `,
})
export class TransactionRefund {
  private readonly store = inject(PreviewStore);
  readonly row = input.required<Transaction>();
  private readonly transactionId = computed(() => this.row().id);
  readonly opened = output<string>();
  readonly resource = new WorkflowResource<RefundStatus>(this.store, () => this.path());
  readonly showPicker = signal(false);
  readonly creditQuery = signal('');
  readonly creditOffset = signal(0);
  readonly credits = new WorkflowResource<CreditPage>(this.store, () => this.path() + '/credits?' + new URLSearchParams({
    query: this.creditQuery(), offset: String(this.creditOffset()), limit: '30',
  }));
  readonly editing = signal(false);
  readonly editError = signal('');
  readonly money = money;
  readonly date = dateLabel;
  readonly reasons = {exact: 'Amount and merchant match', merchant: 'Merchant matches',
    amount: 'Expected amount matches', statement: 'Statement mentions a refund'};

  constructor() {
    effect(() => {
      this.transactionId();
      this.store.activeId();
      untracked(() => {
        this.editing.set(false);
        this.showPicker.set(false);
        this.editError.set('');
        this.resource.status.set('');
        void this.resource.load();
      });
    });
    effect(cleanup => {
      if (!this.showPicker()) return;
      this.creditQuery();
      this.creditOffset();
      const timer = setTimeout(() => void this.credits.load(), 150);
      cleanup(() => clearTimeout(timer));
    });
  }

  status(refund: Tracking): string {
    if (!refund.remaining) return 'Refunded';
    if (!refund.active) return 'Tracking paused';
    return refund.returned ? 'Partially refunded' : 'Waiting for refund';
  }

  edit(): void {
    this.resource.error.set('');
    this.editError.set('');
    this.editing.set(true);
  }

  async save(value: string): Promise<void> {
    this.editError.set('');
    try {
      const amount = minor(value);
      if (amount <= 0 || amount > -this.row().amount) {
        throw new Error('Enter an amount up to the original purchase.');
      }
      if (await this.resource.save('PUT', this.path(), {expected: amount}, 'Refund tracking saved.')) {
        this.editing.set(false);
      }
    } catch (error) {
      this.editError.set(errorText(error));
    }
  }

  stop(): Promise<boolean> {
    return this.resource.save('DELETE', this.path(), undefined, 'Refund tracking paused.');
  }

  decide(id: string, action: 'link' | 'dismiss', linked = false): Promise<boolean> {
    const message = action === 'link' ? 'Refund linked.' : linked ? 'Refund unlinked.' : 'Suggestion dismissed.';
    return this.resource.save('PUT', this.path() + '/matches/' + encodeURIComponent(id), {action}, message);
  }

  openPicker(): void {
    this.creditQuery.set('');
    this.creditOffset.set(0);
    this.resource.error.set('');
    this.showPicker.set(true);
  }

  searchCredits(value: string): void {
    this.creditOffset.set(0);
    this.creditQuery.set(value);
  }

  previousCredits(): void {
    this.creditOffset.update(offset => Math.max(0, offset - 30));
  }

  async selectCredit(id: string): Promise<void> {
    if (await this.decide(id, 'link')) this.showPicker.set(false);
  }

  private path(): string {
    return '/transactions/' + encodeURIComponent(this.transactionId()) + '/refund';
  }
}
