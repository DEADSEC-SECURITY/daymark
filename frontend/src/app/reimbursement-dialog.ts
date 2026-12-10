import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { dateLabel, money, type Transaction } from './finance';
import { FormSelect } from './form-select';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { Modal } from './ui';
import { errorText, initials, minor, WorkflowResource } from './workflow-tools';

interface ReimbursementRow { id: string; merchant: string; amount: number; date: string; currency: string }
interface Reimbursement {
  id: string; person: string; expected: number; received: number; remaining: number; currency: string;
  purchases: ReimbursementRow[]; payments: ReimbursementRow[];
}
interface SharedReimbursement {
  id: string; owner: string; createdOn: string; expected: number; received: number; remaining: number; currency: string;
}

/** Lists every reimbursement, or starts one for several purchases selected in the ledger. */
@Component({
  selector: 'daymark-reimbursement-dialog',
  imports: [FormSelect, Icon, Modal],
  templateUrl: './reimbursement-dialog.html',
  styles: `
    .reimbursement-tabs { justify-self: start; }
    .reimbursement-tabs button { display: inline-flex; align-items: center; gap: 6px; min-block-size: 40px; padding-inline: 14px; }
    .reimbursement-tabs small { font-weight: 500; }
    .reimbursement-list { display: grid; margin: 0; padding: 0; list-style: none; }
    .reimbursement-list li + li { border-block-start: 1px solid var(--line); }
    .reimbursement-list .empty { padding: 14px 0 4px; }
    .reimbursement-row { display: flex; align-items: center; gap: 12px; inline-size: 100%; min-block-size: 68px; padding: 8px 0;
      border: 0; background: none; text-align: start; font-variant-numeric: tabular-nums; }
    button.reimbursement-row:hover .reimbursement-main > strong { text-decoration: underline; text-underline-offset: 3px; }
    .reimbursement-row > svg { flex: none; width: 18px; height: 18px; color: var(--muted); }
    .reimbursement-row .text-action { flex: none; min-block-size: 44px; }
    .reimbursement-avatar { flex: none; display: grid; place-items: center; width: 40px; height: 40px; border-radius: 50%;
      background: var(--teal-soft); font-size: .88rem; font-weight: 650; }
    .reimbursement-main { display: grid; gap: 4px; flex: 1 1 auto; min-width: 0; overflow-wrap: anywhere; }
    .reimbursement-main strong, .reimbursement-amount strong { font-weight: 620; }
    .reimbursement-row small { display: block; color: var(--muted); }
    .reimbursement-amount { display: grid; gap: 1px; flex: none; justify-items: end; text-align: end; }
    .reimbursement-amount strong { font-weight: 650; }
    .reimbursement-hint { font-size: .85rem; }
    .reimbursement-covers { margin: 0; padding: 0; list-style: none; max-block-size: 220px; overflow-y: auto;
      border: 1px solid var(--line); border-radius: 10px; font-variant-numeric: tabular-nums; }
    .reimbursement-covers li { display: flex; align-items: center; justify-content: space-between; gap: 12px; min-block-size: 44px;
      padding: 4px 14px; border-block-start: 1px solid var(--line); }
    .reimbursement-covers li:first-child { border-block-start: 0; }
    .reimbursement-covers li > span { display: grid; gap: 1px; min-width: 0; overflow-wrap: anywhere; }
    .reimbursement-covers strong { font-weight: 620; }
    .reimbursement-covers small { color: var(--muted); }
  `,
})
export class ReimbursementDialog {
  private readonly store = inject(PreviewStore);
  private readonly requestId = crypto.randomUUID();
  readonly purchases = input<Transaction[]>([]);
  readonly closed = output<void>();
  readonly selecting = output<void>();
  readonly opened = output<string>();
  readonly changed = output<void>();
  readonly tab = signal<'open' | 'paid' | 'shared'>('open');
  readonly personId = signal('');
  readonly newPersonName = signal('');
  readonly busy = signal(false);
  readonly error = signal('');
  readonly list = new WorkflowResource<Reimbursement[]>(this.store, () => '/reimbursements');
  readonly shared = new WorkflowResource<SharedReimbursement[]>(this.store, () => '/reimbursements/shared');
  readonly people = new WorkflowResource<{id: string; name: string}[]>(this.store, () => '/people');
  readonly open = computed(() => (this.list.data() ?? []).filter(entry => entry.remaining > 0));
  readonly paid = computed(() => (this.list.data() ?? []).filter(entry => !entry.remaining));
  readonly total = computed(() => this.purchases().reduce((sum, row) => sum - row.amount, 0));
  readonly currency = computed(() => this.purchases()[0]?.currency ?? 'USD');
  readonly summary = computed(() => {
    const count = this.purchases().length;
    return count + (count === 1 ? ' purchase' : ' purchases') + ' · ' + money(this.total(), false, this.currency()) + ' in total';
  });
  readonly money = money;
  readonly date = dateLabel;
  readonly initials = initials;

  constructor() {
    effect(() => {
      const draft = this.purchases().length > 0;
      untracked(() => {
        if (!draft) {
          void this.list.load();
          void this.shared.load();
          return;
        }
        void this.people.load().then(() => this.personId.set(this.people.data()?.[0]?.id ?? ''));
      });
    });
  }

  covers(entry: Reimbursement): string {
    const [first, ...rest] = entry.purchases;
    const dates = entry.purchases.map(row => row.date).sort();
    return first.merchant + (rest.length ? ' and ' + rest.length + ' more · since ' : ' · ') + dateLabel(dates[0], true);
  }

  share(entry: Reimbursement): number {
    return entry.expected > 0 ? Math.min(100, Math.max(0, entry.received / entry.expected * 100)) : 0;
  }

  owed(entry: Reimbursement): string {
    if (!entry.remaining) return 'paid back';
    return entry.received ? 'of ' + money(entry.expected, false, entry.currency) + ' owed' : 'still owed';
  }

  async create(value: string): Promise<void> {
    const person = this.personId();
    const name = this.newPersonName().trim();
    if (!person && !name) {
      this.error.set('Choose a person or enter their name.');
      return;
    }
    let expected: number;
    try {
      expected = value.trim() ? minor(value) : this.total();
      if (expected <= 0 || expected > this.total()) throw new Error('Enter an amount up to the purchase total.');
    } catch (error) {
      this.error.set(errorText(error));
      return;
    }
    const first = this.purchases()[0].id;
    if (await this.mutate('PUT', '/reimbursements/' + this.requestId, {
      purchases: this.purchases().map(row => row.id), person_id: person || null, person_name: person ? '' : name, expected,
    })) this.opened.emit(first);
  }

  async remove(id: string): Promise<void> {
    if (await this.mutate('DELETE', '/reimbursements/' + encodeURIComponent(id))) void this.list.load();
  }

  private async mutate(method: string, path: string, body?: unknown): Promise<boolean> {
    const profile = this.store.activeId();
    if (!profile || !this.store.isOwner() || this.busy()) return false;
    this.busy.set(true);
    this.error.set('');
    try {
      await this.store.api.profile(profile, method, path, body);
      if (profile !== this.store.activeId()) return false;
      this.changed.emit();
      return true;
    } catch (error) {
      this.error.set(errorText(error));
      return false;
    } finally {
      this.busy.set(false);
    }
  }
}
