import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { canTrackReimbursement, dateLabel, money, reimbursementBadges, type ReimbursementBadges, type ReimbursementSummary, type ReimbursementTransaction, type Transaction } from './finance';
import { FormSelect } from './form-select';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { Modal } from './ui';
import { errorText, initials, minor, WorkflowResource } from './workflow-tools';

type Row = ReimbursementTransaction;
interface Payment extends Row { pending: boolean }
interface Candidate extends Payment { accountName: string; institution: string; description: string }
export interface ReimbursementDetail extends ReimbursementSummary {
  canShare?: boolean; shared?: boolean;
  candidates: Candidate[];
}

@Component({
  selector: 'daymark-transaction-reimbursement',
  imports: [FormSelect, Icon, Modal],
  templateUrl: './transaction-reimbursement.html',
  styleUrl: './tracking-card.css',
})
export class TransactionReimbursement {
  private readonly store = inject(PreviewStore);
  readonly row = input.required<Transaction>();
  readonly opened = output<string>();
  readonly changed = output<ReimbursementBadges>();
  /** Asks the ledger to let the owner tick more purchases, starting with this one. */
  readonly selecting = output<Transaction>();
  private readonly transactionId = computed(() => this.row().id);
  /** What this card just did, until the ledger row carries the same label. */
  private readonly local = signal<{transaction: string; group: string | null} | null>(null);
  readonly groupId = computed(() => {
    const local = this.local();
    return local?.transaction === this.transactionId() ? local.group : this.row().reimbursement?.id ?? null;
  });
  readonly role = computed(() => {
    const local = this.local();
    if (local?.transaction === this.transactionId()) return local.group ? 'purchase' : null;
    return this.row().reimbursement?.role ?? null;
  });
  readonly eligible = computed(() => !this.groupId() && canTrackReimbursement(
    {...this.row(), reimbursement: null}, this.store.profile().categories));
  readonly detail = new WorkflowResource<ReimbursementDetail>(this.store, () => this.path());
  readonly people = new WorkflowResource<{id: string; name: string}[]>(this.store, () => '/people');
  readonly search = new WorkflowResource<ReimbursementDetail>(this.store,
    () => this.path() + '?' + new URLSearchParams({query: this.query().trim()}));
  readonly editing = signal(false);
  readonly personId = signal('');
  readonly personName = signal('');
  readonly confirmStop = signal(false);
  readonly showPicker = signal(false);
  readonly query = signal('');
  readonly busy = signal(false);
  readonly error = signal('');
  readonly status = signal('');
  readonly suggestions = computed(() => (this.detail.data()?.candidates ?? []).filter(row => !row.pending).slice(0, 3));
  readonly found = computed(() => (this.query().trim() ? this.search.data() : this.detail.data())?.candidates ?? []);
  readonly others = computed(() => (this.detail.data()?.purchases ?? []).length > 1);
  readonly hasPending = computed(() => this.row().pending ||
    this.detail.data()?.purchases.some(purchase => purchase.pending));
  readonly money = money;
  readonly date = dateLabel;
  readonly initials = initials;
  private requestId = crypto.randomUUID();

  constructor() {
    effect(() => {
      this.transactionId();
      this.store.activeId();
      untracked(() => {
        this.local.set(null);
        this.editing.set(false);
        this.confirmStop.set(false);
        this.showPicker.set(false);
        this.error.set('');
        this.status.set('');
      });
    });
    effect(() => {
      if (!this.groupId()) return;
      this.row().pending;
      this.row().amount;
      untracked(() => void this.detail.load());
    });
    effect(cleanup => {
      if (!this.showPicker() || !this.query().trim()) return;
      const timer = setTimeout(() => void this.search.load(), 150);
      cleanup(() => clearTimeout(timer));
    });
  }

  pill(entry: ReimbursementDetail): string {
    if (!entry.remaining) return 'Reimbursed';
    const matches = this.suggestions().length;
    if (matches) return 'Waiting · ' + matches + (matches === 1 ? ' possible match' : ' possible matches');
    return entry.received ? money(entry.remaining, false, entry.currency) + ' still owed' : 'Waiting for payment';
  }

  progress(entry: ReimbursementDetail): number {
    return entry.expected > 0 ? Math.min(100, Math.max(0, entry.received / entry.expected * 100)) : 0;
  }

  covers(entry: ReimbursementDetail): string {
    if (entry.purchases.length < 2) return 'For this purchase';
    const total = entry.purchases.reduce((sum, row) => sum - row.amount, 0);
    return 'For ' + entry.purchases.length + ' purchases, ' + money(total, false, entry.currency) + ' in total';
  }

  /** The purchase a payment card talks about: the one it was most likely for. */
  purchase(entry: ReimbursementDetail): Row | null {
    return entry.purchases[0] ?? null;
  }

  about(original: Row | null): string {
    return original ? ' for ' + original.merchant + ' on ' + dateLabel(original.date, true) : '';
  }

  edit(): void {
    const entry = this.detail.data();
    this.personId.set(entry?.personId ?? '');
    this.personName.set('');
    this.error.set('');
    this.status.set('');
    this.confirmStop.set(false);
    this.editing.set(true);
    void this.people.load().then(() => {
      // A new reimbursement starts on the first saved person, or on the name field when there is none.
      if (!entry && !this.personId()) this.personId.set(this.people.data()?.[0]?.id ?? '');
    });
  }

  async save(value: string): Promise<void> {
    const entry = this.detail.data();
    const person = this.personId();
    const name = this.personName().trim();
    let expected: number;
    try {
      if (!person && !name) throw new Error('Choose a person or enter their name.');
      const limit = entry ? entry.purchases.reduce((sum, row) => sum - row.amount, 0) : -this.row().amount;
      expected = minor(value);
      if (expected <= 0 || expected > limit) throw new Error('Enter an amount up to the purchase total.');
    } catch (error) {
      this.error.set(errorText(error));
      return;
    }
    const who = {person_id: person || null, person_name: person ? '' : name};
    if (entry) {
      if (await this.write('PATCH', this.path(), {...who, expected}, 'Reimbursement saved.')) this.editing.set(false);
      return;
    }
    const transaction = this.transactionId();
    const group = this.requestId;
    const created = await this.write('PUT', '/reimbursements/' + group, {...who, purchases: [transaction], expected},
      'Reimbursement tracking started.', () => this.local.set({transaction, group}));
    if (created) {
      this.requestId = crypto.randomUUID();
      this.editing.set(false);
    }
  }

  link(id: string): Promise<boolean> {
    return this.write('PUT', this.path() + '/payments/' + encodeURIComponent(id), undefined, 'Payment linked.');
  }

  share(enabled: boolean): Promise<boolean> {
    return this.write('PUT', this.path() + '/share', {enabled}, enabled ? 'Reimbursement shared.' : 'Sharing turned off.');
  }

  unlink(id: string): Promise<boolean> {
    return this.write('DELETE', this.path() + '/payments/' + encodeURIComponent(id), undefined, 'Payment unlinked.');
  }

  dismiss(id: string): Promise<boolean> {
    return this.write('PUT', this.path() + '/dismissals/' + encodeURIComponent(id), undefined, 'Suggestion dismissed.');
  }

  async stop(): Promise<void> {
    const transaction = this.transactionId();
    if (await this.write('DELETE', this.path(), undefined, 'Reimbursement tracking stopped.',
      () => this.local.set({transaction, group: null}))) this.confirmStop.set(false);
  }

  openPicker(): void {
    this.query.set('');
    this.error.set('');
    this.showPicker.set(true);
  }

  async pick(id: string): Promise<void> {
    if (await this.link(id)) this.showPicker.set(false);
  }

  private path(): string {
    return '/reimbursements/' + encodeURIComponent(this.groupId() ?? '');
  }

  /** Saves a change, reloads the card, then tells the ledger which rows' labels it affected. */
  private async write(method: string, path: string, body: unknown, message: string, applied?: () => void): Promise<boolean> {
    const profile = this.store.activeId();
    const transaction = this.transactionId();
    if (!profile || !this.store.isOwner() || this.busy()) return false;
    const before = this.detail.data();
    this.busy.set(true);
    this.error.set('');
    this.status.set('');
    try {
      await this.store.api.profile(profile, method, path, body);
      if (profile !== this.store.activeId() || transaction !== this.transactionId()) return false;
      applied?.();
      if (this.groupId()) await this.detail.load();
      if (transaction !== this.transactionId()) return false;
      this.status.set(message);
      this.changed.emit(reimbursementBadges(before, this.groupId() ? this.detail.data() : null));
      return true;
    } catch (error) {
      this.error.set(errorText(error));
      return false;
    } finally {
      this.busy.set(false);
    }
  }
}
