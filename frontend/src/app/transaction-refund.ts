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
  styles: `
    .refund-card { display: grid; gap: 14px; margin-block-start: 18px; padding: 16px; border: 1px solid var(--line);
      border-radius: 12px; background: var(--background); }
    .refund-card.idle { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 4px 12px;
      min-block-size: 48px; padding: 6px 0; border: 0; border-block-start: 1px solid var(--line); border-radius: 0; background: none; }
    .refund-card.idle h3 { color: var(--muted); font-size: 1rem; font-weight: 400; }
    .refund-card.idle > p { flex: 1 1 100%; }
    .refund-header, .refund-actions, .refund-choice { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
    .refund-header { justify-content: space-between; }
    .refund-header h3 { font-size: 1rem; letter-spacing: -.01em; }
    .refund-card p { margin: 0; }
    .refund-meter { block-size: 8px; overflow: hidden; border-radius: 999px; background: var(--line); }
    .refund-meter span { display: block; block-size: 100%; border-radius: inherit; background: var(--teal); }
    .refund-summary { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; margin: 0;
      font-variant-numeric: tabular-nums; }
    .refund-summary dt { color: var(--muted); font-size: .8rem; }
    .refund-summary dd { margin: 2px 0 0; font-weight: 620; overflow-wrap: anywhere; }
    .refund-net { font-size: .87rem; font-variant-numeric: tabular-nums; }
    .refund-net strong { color: var(--ink); }
    .refund-item { display: grid; gap: 12px; padding: 12px 14px; border: 1px solid var(--line); border-radius: 10px;
      background: var(--panel); }
    .refund-item.candidate { border-color: var(--amber-line); }
    .refund-item.linked { grid-template-columns: minmax(0, 1fr) auto; align-items: center; padding-inline-end: 6px; }
    .refund-item-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
    .refund-item small { display: block; }
    .refund-item strong { overflow-wrap: anywhere; }
    .refund-kicker { display: block; color: var(--amber-ink); font-size: .8rem; font-weight: 600; }
    .refund-choice .button { flex: 1 1 0; min-block-size: 44px; }
    .refund-actions { gap: 4px 18px; }
    .refund-item .refund-actions { flex-wrap: nowrap; gap: 4px; }
    .refund-actions .icon-button { min-inline-size: 44px; min-block-size: 44px; }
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
