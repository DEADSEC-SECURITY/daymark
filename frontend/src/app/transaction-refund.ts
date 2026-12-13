import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { dateLabel, money, type RefundBadge, type Transaction } from './finance';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { Modal } from './ui';
import { WorkflowResource, errorText, minor } from './workflow-tools';

interface RefundRow { id: string; merchant: string; date: string; amount: number; currency: string }
interface Candidate extends RefundRow { reason: 'exact' | 'amount' | 'merchant' | 'statement' }
interface ExistingCredit extends RefundRow { accountName: string; description: string; pending: boolean }
interface CreditPage { rows: ExistingCredit[]; nextOffset: number | null; similar: boolean }
interface Tracking {
  expected: number; returned: number; remaining: number; active: boolean;
  credits: (RefundRow & {linkedBy: 'automatic' | 'confirmed'})[]; candidates: Candidate[];
}
interface RefundStatus { eligible?: boolean; tracking?: Tracking | null; original?: RefundRow | null }

@Component({
  selector: 'daymark-transaction-refund',
  imports: [Icon, Modal],
  templateUrl: './transaction-refund.html',
  styleUrl: './tracking-card.css',
})
export class TransactionRefund {
  private readonly store = inject(PreviewStore);
  readonly row = input.required<Transaction>();
  private readonly transactionId = computed(() => this.row().id);
  readonly opened = output<string>();
  readonly changed = output<Record<string, RefundBadge | null>>();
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
      this.row().amount;
      this.row().pending;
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
    const matches = refund.candidates.length;
    if (!matches) return refund.returned ? 'Partially refunded' : 'Waiting for refund';
    return (refund.returned ? 'Partially refunded' : 'Waiting') + ' · ' + matches + (matches === 1 ? ' possible match' : ' possible matches');
  }

  progress(refund: Tracking): number {
    return refund.expected > 0 ? Math.min(100, Math.max(0, refund.returned / refund.expected * 100)) : 0;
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
      if (await this.write('PUT', this.path(), {expected: amount}, 'Refund tracking saved.')) {
        this.editing.set(false);
      }
    } catch (error) {
      this.editError.set(errorText(error));
    }
  }

  stop(): Promise<boolean> {
    return this.write('DELETE', this.path(), undefined, 'Refund tracking paused.');
  }

  decide(id: string, action: 'link' | 'dismiss', linked = false): Promise<boolean> {
    const message = action === 'link' ? 'Refund linked.' : linked ? 'Refund unlinked.' : 'Suggestion dismissed.';
    return this.write('PUT', this.path() + '/matches/' + encodeURIComponent(id), {action}, message);
  }

  /** Saves a change, then tells the ledger which rows' refund badges it affected. */
  private async write(method: string, path: string, body: unknown, message: string): Promise<boolean> {
    const id = this.transactionId();
    const before = this.resource.data()?.tracking;
    const saved = await this.resource.save(method, path, body, message);
    const tracking = this.resource.data()?.tracking;
    if (!saved || id !== this.transactionId()) return saved;
    const badges: Record<string, RefundBadge | null> = {[id]: null};
    for (const row of [...before?.credits ?? [], ...before?.candidates ?? []]) badges[row.id] = null;
    if (tracking) {
      for (const row of tracking.candidates) badges[row.id] = {status: 'possible'};
      for (const row of tracking.credits) badges[row.id] = {status: 'linked'};
      badges[id] = {status: !tracking.remaining ? 'refunded' : tracking.active ? 'due' : 'paused',
        remaining: tracking.remaining, matches: tracking.candidates.length};
    }
    this.changed.emit(badges);
    return saved;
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
