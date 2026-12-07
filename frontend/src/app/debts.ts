import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { money } from './finance';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { Modal, PageTitle } from './ui';
import { dateKey, dayLabel, errorText, minor, WorkflowResource } from './workflow-tools';

type Direction = 'lent' | 'borrowed';
interface Repayment { id: string; paidOn: string; amount: number; note: string }
interface Debt {
  id: string; counterparty: string; direction: Direction; currency: string; principal: number;
  outstanding: number; openedOn: string; dueOn: string | null; note: string; repayments: Repayment[];
}

@Component({
  selector: 'daymark-debts',
  imports: [Icon, Modal, PageTitle],
  templateUrl: './debts.html',
  styleUrl: './debts.css',
})
export default class Debts {
  readonly store = inject(PreviewStore);
  readonly resource = new WorkflowResource<Debt[]>(this.store, () => '/debts');
  readonly dialog = signal<'edit' | 'detail' | null>(null);
  readonly selected = signal('');
  readonly debt = computed(() => this.resource.data()?.find(entry => entry.id === this.selected()) ?? null);
  readonly editor = signal<Debt | null>(null);
  readonly repaymentEdit = signal<Repayment | null>(null);
  readonly confirmRemove = signal(false);
  readonly showSettled = signal(false);
  readonly error = signal('');
  readonly today = dateKey();
  readonly displayDate = (value: string) => dayLabel(value, {month: 'short', day: 'numeric', year: 'numeric'});
  readonly opened = computed(() => (this.resource.data() ?? []).filter(entry => entry.outstanding > 0)
    .sort((a, b) => (a.dueOn ?? '9999').localeCompare(b.dueOn ?? '9999')));
  readonly settled = computed(() => (this.resource.data() ?? []).filter(entry => entry.outstanding === 0));
  readonly shown = computed(() => this.showSettled() ? this.settled() : this.opened());
  readonly balances = computed(() => {
    const totals = new Map<string, {currency: string; lent: number; borrowed: number}>();
    for (const debt of this.opened()) {
      const row = totals.get(debt.currency) ?? {currency: debt.currency, lent: 0, borrowed: 0};
      row[debt.direction] += debt.outstanding;
      totals.set(debt.currency, row);
    }
    return Array.from(totals.values()).sort((a, b) => a.currency.localeCompare(b.currency));
  });

  constructor() {
    effect(() => {
      this.store.activeId();
      const owner = this.store.isOwner();
      untracked(() => {
        this.close();
        this.showSettled.set(false);
        this.resource.status.set('');
        if (owner) void this.resource.load();
      });
    });
  }

  figure(amount: number, currency: string): string {
    return money(amount, false, currency);
  }

  overdue(debt: Debt): boolean {
    return !!debt.dueOn && debt.dueOn < this.today && debt.outstanding > 0;
  }

  close(): void {
    this.dialog.set(null);
    this.selected.set('');
    this.error.set('');
  }

  openDetail(entry: Debt): void {
    this.error.set('');
    this.resource.error.set('');
    this.repaymentEdit.set(null);
    this.confirmRemove.set(false);
    this.selected.set(entry.id);
    this.dialog.set('detail');
  }

  openEditor(entry?: Debt): void {
    this.error.set('');
    this.resource.error.set('');
    this.confirmRemove.set(false);
    this.editor.set(entry ?? {
      id: crypto.randomUUID(), counterparty: '', currency: 'USD', direction: 'lent', principal: 0, outstanding: 0,
      openedOn: this.today, dueOn: null, note: '', repayments: [],
    });
    this.dialog.set('edit');
  }

  cancelEditor(): void {
    if (this.resource.saving()) return;
    const entry = this.debt();
    if (entry) this.openDetail(entry);
    else this.close();
  }

  async saveDebt(event: Event, form: HTMLFormElement, entry: Debt): Promise<void> {
    event.preventDefault();
    this.error.set('');
    const values = new FormData(form);
    try {
      const amount = minor(String(values.get('principal')));
      const name = String(values.get('counterparty')).trim();
      if (!name || amount <= 0) throw new Error('Enter a name and an amount greater than zero.');
      const ok = await this.resource.save('PUT', '/debts/' + entry.id, {
        counterparty: name, direction: values.get('direction'), currency: String(values.get('currency')).trim().toUpperCase(),
        principal: amount, opened_on: values.get('openedOn'), due_on: values.get('dueOn') || null, note: values.get('note'),
      }, 'Debt saved.');
      if (!ok) return;
      const saved = this.resource.data()?.find(row => row.id === entry.id);
      if (saved) this.openDetail(saved);
      else this.close();
    } catch (error) { this.error.set(errorText(error)); }
  }

  openRepayment(entry?: Repayment): void {
    this.error.set('');
    this.resource.error.set('');
    this.confirmRemove.set(false);
    this.repaymentEdit.set(entry ?? {id: crypto.randomUUID(), paidOn: this.today, amount: 0, note: ''});
  }

  async saveRepayment(event: Event, debt: Debt, entry: Repayment, amount: string, date: string, note: string): Promise<void> {
    event.preventDefault();
    this.error.set('');
    try {
      const value = minor(amount);
      if (value <= 0 || value > debt.outstanding + entry.amount) {
        throw new Error('Enter a positive repayment within the outstanding balance.');
      }
      const ok = await this.resource.save('PUT', this.repaymentPath(debt, entry), {
        amount: value, paid_on: date, note,
      }, 'Repayment saved.');
      if (ok) this.repaymentEdit.set(null);
    } catch (error) { this.error.set(errorText(error)); }
  }

  async removeRepayment(debt: Debt, entry: Repayment): Promise<void> {
    if (await this.resource.save('DELETE', this.repaymentPath(debt, entry), undefined, 'Repayment removed.')) {
      this.repaymentEdit.set(null);
    }
  }

  async removeDebt(debt: Debt): Promise<void> {
    if (await this.resource.save('DELETE', '/debts/' + debt.id, undefined, 'Debt removed.')) this.close();
  }

  private repaymentPath(debt: Debt, entry: Repayment): string {
    return '/debts/' + debt.id + '/repayments/' + entry.id;
  }
}
