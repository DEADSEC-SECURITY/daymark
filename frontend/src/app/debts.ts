import { FormSelect } from './form-select';
import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';
import { RouterLink } from '@angular/router';
import { DebtPayoff } from './debt-payoff';
import { money, type ReimbursementSummary } from './finance';
import { Icon } from './icon';
import { CurrencyReadout } from './currency-readout';
import { PreviewStore } from './preview-store';
import { Modal, PageTitle } from './ui';
import { currencyCodes, dateKey, dayLabel, errorText, initials, minor, WorkflowResource } from './workflow-tools';

type Direction = 'lent' | 'borrowed';
type DebtTab = 'payoff' | 'open' | 'settled' | 'shared' | 'people';
interface Person { id: string; name: string; linked: boolean; email: string | null }
interface DebtDocument { id: string; name: string }
interface PendingDocument { id: string; file: File }
interface Repayment {
  id: string; paidOn: string; amount: number; note?: string;
  interestPaid: number; principalPaid: number; balanceAfter: number;
}
interface Debt {
  id: string; counterparty: string; direction: Direction; currency: string; principal: number;
  outstanding: number; openedOn: string; dueOn: string | null; note: string; repayments: Repayment[];
  interestBps: number; graceThrough: string | null; interestAccrued: number; interestPaid: number;
  principalOutstanding: number; interestOutstanding: number; amountRepaid: number; asOf: string; personId: string | null;
  shared: boolean; documents: DebtDocument[]; ownerProfileId?: string; unread?: boolean;
}

const currencyNames = new Intl.DisplayNames('en', { type: 'currency' });
const maxDocuments = 20;
const maxDocumentSize = 5 * 1024 * 1024;

function normalize(value: string): string {
  return value.toLowerCase().trim().replace(/\s+/g, ' ');
}

function searchable(value: string): string {
  return normalize(value).normalize('NFD').replace(/\p{M}/gu, '');
}

function matchScore(name: string, query: string): number {
  if (name === query) return 0;
  if (name.startsWith(query)) return 1;
  if (name.includes(query)) return 2;
  // A small edit-distance allowance for misspelled name parts.
  if (query.length < 3) return Infinity;
  return Math.min(...[name, ...name.split(' ')].map(word => {
    let previous = Array.from({length: query.length + 1}, (_, index) => index);
    for (const char of word.slice(0, query.length)) {
      const next = [previous[0] + 1];
      for (let i = 1; i <= query.length; i++) {
        next[i] = Math.min(next[i - 1] + 1, previous[i] + 1, previous[i - 1] + Number(query[i - 1] !== char));
      }
      previous = next;
    }
    const distance = previous[query.length];
    return distance <= (query.length >= 6 ? 2 : 1) ? 3 + distance : Infinity;
  }));
}

@Component({
  selector: 'daymark-debts',
  imports: [FormSelect, DebtPayoff, Icon, Modal, NgTemplateOutlet, PageTitle, RouterLink],
  templateUrl: './debts.html',
  styleUrl: './debts.css',
})
export default class Debts {
  readonly store = inject(PreviewStore);
  readonly readout = inject(CurrencyReadout);
  readonly resource = new WorkflowResource<Debt[]>(this.store, () => '/debts');
  readonly reimbursements = new WorkflowResource<ReimbursementSummary[]>(this.store, () => '/reimbursements');
  readonly people = new WorkflowResource<Person[]>(this.store, () => '/people');
  readonly shared = new WorkflowResource<Debt[]>(this.store, () => '/debts/shared');
  readonly dialog = signal<'edit' | 'detail' | 'person' | null>(null);
  readonly selected = signal('');
  readonly debt = computed(() => this.tab() === 'shared'
    ? this.shared.data()?.find(entry => this.rowKey(entry) === this.selected()) ?? null
    : this.resource.data()?.find(entry => entry.id === this.selected()) ?? null);
  readonly editor = signal<Debt | null>(null);
  readonly personEditor = signal<Person | null>(null);
  readonly personFilter = signal<Person | null>(null);
  readonly personSearch = signal('');
  readonly personChoice = signal<Person | null>(null);
  readonly pickerOpen = signal(false);
  readonly shareWithPerson = signal(false);
  readonly direction = signal<Direction>('lent');
  readonly documentToRemove = signal('');
  readonly pendingDocuments = signal<PendingDocument[]>([]);
  readonly documentsSaving = signal(false);
  readonly documentError = signal('');
  readonly busy = computed(() => this.resource.saving() || this.documentsSaving());
  readonly matches = computed(() => (this.people.data() ?? [])
    .map(person => ({ person, score: matchScore(searchable(person.name), searchable(this.personSearch())) }))
    .filter(match => Number.isFinite(match.score))
    .sort((a, b) => a.score - b.score || a.person.name.localeCompare(b.person.name))
    .slice(0, 5).map(match => match.person));
  readonly exactMatch = computed(() => this.matches().find(person => normalize(person.name) === normalize(this.personSearch())));
  readonly unreadCount = computed(() => this.shared.data()?.filter(entry => entry.unread).length ?? 0);
  readonly tabs: {id: DebtTab; title: string}[] = [
    {id: 'payoff', title: 'Payoff planner'}, {id: 'open', title: 'Personal loans'}, {id: 'settled', title: 'Settled'},
    {id: 'shared', title: 'Shared with me'}, {id: 'people', title: 'People'},
  ];
  readonly repaymentEdit = signal<Repayment | null>(null);
  readonly confirmRemove = signal(false);
  readonly tab = signal<DebtTab>('payoff');
  readonly error = signal('');
  readonly today = dateKey();
  readonly displayDate = (value: string) => dayLabel(value, {month: 'short', day: 'numeric', year: 'numeric'});
  readonly opened = computed(() => (this.resource.data() ?? []).filter(entry => entry.outstanding > 0)
    .sort((a, b) => (a.dueOn ?? '9999').localeCompare(b.dueOn ?? '9999')));
  readonly settled = computed(() => (this.resource.data() ?? []).filter(entry => entry.outstanding === 0));
  readonly showsReimbursements = computed(() => this.tab() === 'open' || this.tab() === 'settled' ||
    (this.tab() === 'people' && !!this.personFilter()));
  readonly shownReimbursements = computed(() => {
    const tab = this.tab();
    if (!this.showsReimbursements()) return [];
    return (this.reimbursements.data() ?? []).filter(entry => tab === 'people'
      ? entry.personId === this.personFilter()?.id : (entry.remaining > 0) === (tab === 'open'));
  });
  readonly shown = computed(() => {
    if (this.tab() === 'shared') return this.shared.data() ?? [];
    if (this.tab() === 'people') return this.personFilter()
      ? (this.resource.data() ?? []).filter(debt => debt.personId === this.personFilter()?.id)
      : [];
    return this.tab() === 'settled' ? this.settled() : this.opened();
  });
  readonly balances = computed(() => {
    const totals = new Map<string, {currency: string; lent: number; borrowed: number}>();
    const add = (amount: number, source: string, date: string, direction: Direction) => {
      const converted = this.readout.amount(amount, source, date);
      const currency = converted === null ? source : this.store.primaryCurrency()!;
      const row = totals.get(currency) ?? {currency, lent: 0, borrowed: 0};
      row[direction] += converted ?? amount;
      totals.set(currency, row);
    };
    for (const debt of this.opened()) add(debt.outstanding, debt.currency, debt.asOf, debt.direction);
    for (const entry of this.reimbursements.data() ?? []) {
      if (entry.remaining > 0) add(entry.remaining, entry.currency, this.today, 'lent');
    }
    return Array.from(totals.values()).sort((a, b) => a.currency.localeCompare(b.currency));
  });

  constructor() {
    effect(() => {
      const rows = [...(this.resource.data() ?? []), ...(this.shared.data() ?? [])];
      if (!this.store.primaryCurrency()) return;
      const days = rows.flatMap(debt => [debt.asOf, debt.openedOn, ...debt.repayments.map(payment => payment.paidOn)]
        .map(date => ({date, currency: debt.currency})));
      for (const entry of this.reimbursements.data() ?? []) days.push({date: this.today, currency: entry.currency});
      untracked(() => void this.readout.load(days));
    });
    effect(() => {
      this.store.activeId();
      const owner = this.store.isOwner();
      untracked(() => {
        this.close();
        this.tab.set('payoff');
        this.personFilter.set(null);
        this.resource.status.set('');
        if (owner) {
          void this.resource.load();
          void this.reimbursements.load();
          void this.people.load();
          void this.shared.load();
        }
      });
    });
  }

  figure(amount: number, currency: string): string {
    return money(amount, false, currency);
  }

  currencyOptions(currency: string): string[] {
    return Array.from(new Set([currency, ...currencyCodes])).sort();
  }

  currencyName(currency: string): string {
    return currencyNames.of(currency) ?? currency;
  }

  readonly initials = initials;

  repaidShare(debt: Debt): number {
    return debt.principal > 0 ? Math.min(100, Math.max(0, (debt.principal - debt.principalOutstanding) * 100 / debt.principal)) : 0;
  }

  detailContext(debt: Debt): string {
    return 'Personal loan' + (debt.ownerProfileId ? ' · shared by ' + debt.counterparty : debt.shared ? ' · shared with ' + debt.counterparty : '');
  }

  rowKey(entry: Debt): string {
    return entry.ownerProfileId ? entry.ownerProfileId + '/' + entry.id : entry.id;
  }

  overdue(debt: Debt): boolean {
    return !!debt.dueOn && debt.dueOn < this.today && debt.outstanding > 0;
  }

  close(): void {
    this.dialog.set(null);
    this.selected.set('');
    this.error.set('');
    this.documentToRemove.set('');
    this.pendingDocuments.set([]);
    this.documentError.set('');
    this.pickerOpen.set(false);
  }

  openDetail(entry: Debt): void {
    this.error.set('');
    this.resource.error.set('');
    this.repaymentEdit.set(null);
    this.confirmRemove.set(false);
    this.documentToRemove.set('');
    this.selected.set(this.rowKey(entry));
    this.dialog.set('detail');
    if (entry.ownerProfileId && entry.unread) {
      void this.shared.save('PUT', '/debts/shared/' + this.rowKey(entry) + '/seen', undefined, '');
    }
  }

  openEditor(entry?: Debt): void {
    if (this.tab() === 'payoff') this.tab.set('open');
    this.error.set('');
    this.resource.error.set('');
    this.confirmRemove.set(false);
    if (!entry) {
      this.pendingDocuments.set([]);
      this.documentError.set('');
    }
    this.personChoice.set(this.people.data()?.find(person => person.id === entry?.personId) ?? null);
    this.personSearch.set(entry?.counterparty ?? '');
    this.shareWithPerson.set(entry?.shared ?? false);
    this.direction.set(entry?.direction ?? 'lent');
    this.pickerOpen.set(false);
    this.editor.set(entry ?? {
      id: crypto.randomUUID(), counterparty: '', currency: 'USD', direction: 'lent', principal: 0, outstanding: 0,
      openedOn: this.today, dueOn: null, note: '', repayments: [],
      interestBps: 0, graceThrough: null, interestAccrued: 0, interestPaid: 0, asOf: this.today,
      principalOutstanding: 0, interestOutstanding: 0, amountRepaid: 0, personId: null, shared: false, documents: [],
    });
    this.dialog.set('edit');
  }

  openPerson(person?: Person): void {
    this.people.error.set('');
    this.personEditor.set(person ?? {id: crypto.randomUUID(), name: '', linked: false, email: null});
    this.dialog.set('person');
  }

  async savePerson(event: Event, person: Person, name: string, email: string): Promise<void> {
    event.preventDefault();
    const account = email.trim() || null;
    const changes = account === person.email ? {name} : {name, email: account};
    if (await this.people.save('PUT', '/people/' + person.id, changes, 'Person saved.')) {
      await this.resource.load();
      if (this.personFilter()?.id === person.id) {
        this.personFilter.set(this.people.data()?.find(row => row.id === person.id) ?? null);
      }
      this.close();
    }
  }

  changePerson(name: string): void {
    this.personSearch.set(name);
    this.personChoice.set(null);
    this.shareWithPerson.set(false);
    this.pickerOpen.set(true);
  }

  choosePerson(person: Person | null): void {
    this.personChoice.set(person);
    if (person) this.personSearch.set(person.name);
    this.shareWithPerson.set(this.editor()?.personId === person?.id && !!this.editor()?.shared);
    this.pickerOpen.set(false);
  }

  pickerEnter(event: Event): void {
    if (!this.pickerOpen() || !this.personSearch().trim()) return;
    event.preventDefault();
    this.choosePerson(this.exactMatch() ?? null);
  }

  closePicker(event: Event): void {
    if (!this.pickerOpen()) return;
    event.stopPropagation();
    this.pickerOpen.set(false);
  }

  cancelEditor(): void {
    if (this.busy()) return;
    this.pendingDocuments.set([]);
    this.documentError.set('');
    const entry = this.debt();
    if (entry) this.openDetail(entry);
    else this.close();
  }

  async saveDebt(event: Event, form: HTMLFormElement, entry: Debt): Promise<void> {
    event.preventDefault();
    if (this.busy()) return;
    const profile = this.store.activeId();
    this.error.set('');
    const values = new FormData(form);
    try {
      const amount = minor(String(values.get('principal')));
      const name = this.personSearch().trim();
      if (!name || amount <= 0) throw new Error('Enter a name and an amount greater than zero.');
      const interest = minor(String(values.get('interest') || '0'));
      if (interest < 0 || interest > 100_000) throw new Error('Enter an annual interest rate between 0% and 1,000%.');
      const person = this.personChoice() ?? this.exactMatch();
      if (this.tab() === 'shared') this.tab.set('open');
      const ok = await this.resource.save('PUT', '/debts/' + entry.id, {
        counterparty: name, person_id: person?.id ?? null, share: this.shareWithPerson(),
        direction: values.get('direction'), currency: values.get('currency'),
        principal: amount, opened_on: values.get('openedOn'), due_on: values.get('dueOn') || null, note: values.get('note'),
        interest_bps: interest, grace_through: values.get('graceThrough') || null,
      }, 'Debt saved.');
      if (!ok || profile !== this.store.activeId()) return;
      if (!person) void this.people.load();
      this.documentError.set('');
      if (this.pendingDocuments().length) await this.uploadDocuments(entry.id);
      if (profile !== this.store.activeId()) return;
      const saved = this.resource.data()?.find(row => row.id === entry.id);
      if (saved) this.openDetail(saved);
      else if (!this.pendingDocuments().length) this.close();
    } catch (error) { this.error.set(errorText(error)); }
  }

  openRepayment(entry?: Repayment): void {
    this.error.set('');
    this.resource.error.set('');
    this.confirmRemove.set(false);
    this.repaymentEdit.set(entry ?? {id: crypto.randomUUID(), paidOn: this.today, amount: 0,
      principalPaid: 0, interestPaid: 0, balanceAfter: 0, note: ''});
  }

  async saveRepayment(event: Event, debt: Debt, entry: Repayment, amount: string, date: string, note: string): Promise<void> {
    event.preventDefault();
    this.error.set('');
    try {
      const value = minor(amount);
      if (value <= 0) throw new Error('Enter a positive repayment.');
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

  private documentPath(debtId: string, id: string): string {
    return '/debts/' + debtId + '/documents/' + id;
  }

  documentLink(debt: Debt, document: DebtDocument): string {
    return '/api/profiles/' + encodeURIComponent(this.store.activeId()) + this.documentPath(debt.id, document.id);
  }

  chooseDocuments(debt: Debt, input: HTMLInputElement, uploadNow = false): void {
    const files = Array.from(input.files ?? []);
    input.value = '';
    if (!files.length || this.busy()) return;
    const queue = this.pendingDocuments().slice();
    const messages: string[] = [];
    const existing = this.resource.data()?.find(row => row.id === debt.id)?.documents.length ?? debt.documents.length;
    for (const file of files) {
      if (file.size <= 0 || file.size > maxDocumentSize || !/\.(pdf|jpe?g|png)$/i.test(file.name)) {
        messages.push('Choose PDF, JPEG, or PNG files up to 5 MB.');
      } else if (queue.some(entry => entry.file.name === file.name && entry.file.size === file.size &&
          entry.file.lastModified === file.lastModified)) {
        continue;
      } else if (existing + queue.length >= maxDocuments) {
        messages.push('A debt can have up to 20 documents.');
      } else {
        queue.push({id: crypto.randomUUID(), file});
      }
    }
    const added = queue.length > this.pendingDocuments().length;
    this.pendingDocuments.set(queue);
    this.documentError.set([...new Set(messages)].join(' '));
    if (uploadNow && added && !messages.length) void this.uploadDocuments(debt.id);
  }

  discardPendingDocument(id: string): void {
    this.pendingDocuments.update(queue => queue.filter(item => item.id !== id));
    this.documentError.set('');
  }

  async uploadDocuments(debtId: string): Promise<void> {
    const profile = this.store.activeId();
    if (!profile || !this.store.isOwner() || this.busy() || !this.pendingDocuments().length) return;
    this.documentsSaving.set(true);
    this.documentError.set('');
    let uploaded = 0;
    try {
      for (const item of this.pendingDocuments()) {
        if (profile !== this.store.activeId()) return;
        try {
          await this.store.api.profile(profile, 'PUT', this.documentPath(debtId, item.id), item.file,
            {'X-Daymark-Filename': encodeURIComponent(item.file.name)});
        } catch (error) {
          if (profile === this.store.activeId()) {
            this.documentError.set(`Could not attach “${item.file.name}”. ${errorText(error)}`);
          }
          break;
        }
        if (profile !== this.store.activeId()) return;
        this.pendingDocuments.update(queue => queue.filter(entry => entry.id !== item.id));
        uploaded++;
      }
      if (profile === this.store.activeId() && uploaded) {
        this.resource.status.set(uploaded === 1 ? 'Document attached.' : `${uploaded} documents attached.`);
        await this.resource.load();
      }
    } finally {
      this.documentsSaving.set(false);
    }
  }

  async removeDocument(debt: Debt, document: DebtDocument): Promise<void> {
    this.error.set('');
    if (await this.resource.save('DELETE', this.documentPath(debt.id, document.id), undefined, 'Document removed.')) {
      this.documentToRemove.set('');
    }
  }

  private repaymentPath(debt: Debt, entry: Repayment): string {
    return '/debts/' + debt.id + '/repayments/' + entry.id;
  }
}
