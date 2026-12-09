import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { dateLabel, money, type Transaction } from './finance';
import { FormSelect } from './form-select';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { Modal } from './ui';
import { errorText, minor, WorkflowResource } from './workflow-tools';

interface ReimbursementRow { id: string; merchant: string; amount: number; date: string; currency: string }
interface Reimbursement {
  id: string; person: string; expected: number; received: number; remaining: number; currency: string;
  purchases: ReimbursementRow[]; payments: ReimbursementRow[];
}
interface ReimbursementDetail extends Reimbursement {
  candidates: (ReimbursementRow & {accountName: string; institution: string; description: string; pending: boolean})[];
}

@Component({
  selector: 'daymark-reimbursement-dialog',
  imports: [FormSelect, Icon, Modal],
  templateUrl: './reimbursement-dialog.html',
  styles: `
    .reimbursement-list { display: grid; margin: 0; padding: 0; list-style: none; }
    .reimbursement-row { display: flex; align-items: center; justify-content: space-between; gap: 8px 12px;
      min-block-size: 60px; padding-block: 8px; border-block-start: 1px solid var(--line); font-variant-numeric: tabular-nums; }
    .reimbursement-list .empty { padding: 14px 0 4px; border-block-start: 1px solid var(--line); }
    .reimbursement-row > span { display: grid; gap: 1px; flex: 1 1 auto; min-width: 0; overflow-wrap: anywhere; }
    .reimbursement-row strong { font-weight: 620; }
    .reimbursement-row small { display: block; color: var(--muted); }
    .reimbursement-row .text-action { justify-self: start; color: var(--ink); font-weight: 620; text-align: start; }
    .reimbursement-row .button { flex: none; min-block-size: 44px; padding-inline: 12px; font-size: .88rem; }
    .reimbursement-row .icon-button { flex: none; min-inline-size: 44px; min-block-size: 44px; color: var(--muted); }
    .reimbursement-row .icon-button svg { width: 17px; height: 17px; }
    .reimbursement-amounts { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); margin: 0;
      border: 1px solid var(--line); border-radius: 10px; overflow: hidden; font-variant-numeric: tabular-nums; }
    .reimbursement-amounts div { display: grid; gap: 1px; padding: 10px 14px; }
    .reimbursement-amounts div + div { border-inline-start: 1px solid var(--line); }
    .reimbursement-amounts div:last-child { background: #f3f8f4; }
    .reimbursement-amounts dt { color: var(--muted); font-size: .83rem; }
    .reimbursement-amounts dd { margin: 0; font-size: 1.07rem; font-weight: 650; overflow-wrap: anywhere; }
    .reimbursement-back { gap: 2px; justify-self: start; min-block-size: 32px; font-size: .86rem; }
    .reimbursement-back svg { width: 16px; height: 16px; }
    h3 { font-size: 1rem; letter-spacing: -.01em; margin-block-start: 6px; }
  `,
})
export class ReimbursementDialog {
  private readonly store = inject(PreviewStore);
  private readonly requestId = crypto.randomUUID();
  readonly purchases = input<Transaction[]>([]);
  readonly initialGroup = input<string | null>(null);
  readonly closed = output<void>();
  readonly selecting = output<void>();
  readonly opened = output<string>();
  readonly changed = output<void>();
  readonly group = signal<string | null>(null);
  readonly query = signal('');
  readonly personId = signal('');
  readonly newPersonName = signal('');
  readonly confirmStop = signal(false);
  readonly busy = signal(false);
  readonly error = signal('');
  readonly list = new WorkflowResource<Reimbursement[]>(this.store, () => '/reimbursements');
  readonly people = new WorkflowResource<{id: string; name: string}[]>(this.store, () => '/people');
  readonly detail = new WorkflowResource<ReimbursementDetail>(this.store, () => this.path());
  readonly search = new WorkflowResource<ReimbursementDetail>(this.store,
    () => this.path() + '?' + new URLSearchParams({query: this.query().trim()}));
  readonly candidates = computed(() => (this.query().trim() ? this.search.data() : this.detail.data())?.candidates ?? []);
  readonly total = computed(() => this.purchases().reduce((sum, row) => sum - row.amount, 0));
  readonly currency = computed(() => this.purchases()[0]?.currency ?? 'USD');
  readonly title = computed(() => this.group() ? 'Reimbursement' : this.purchases().length ? 'Track reimbursement' : 'Reimbursements');
  readonly money = money;
  readonly date = dateLabel;

  constructor() {
    effect(() => {
      const initial = this.initialGroup();
      const draft = this.purchases().length > 0;
      untracked(() => {
        this.group.set(initial);
        if (draft) void this.people.load();
        else if (!initial) void this.list.load();
      });
    });
    effect(() => {
      if (!this.group()) return;
      untracked(() => void this.detail.load());
    });
    effect(cleanup => {
      if (!this.group() || !this.query().trim()) return;
      const timer = setTimeout(() => void this.search.load(), 140);
      cleanup(() => clearTimeout(timer));
    });
  }

  selectGroup(id: string): void {
    this.error.set('');
    this.query.set('');
    this.confirmStop.set(false);
    this.group.set(id);
  }

  back(): void {
    this.error.set('');
    this.group.set(null);
    void this.list.load();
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
    if (await this.mutate('PUT', '/reimbursements/' + this.requestId, {
      purchases: this.purchases().map(row => row.id), person_id: person || null, person_name: name, expected,
    })) this.selectGroup(this.requestId);
  }

  async payment(id: string, action: 'PUT' | 'DELETE'): Promise<void> {
    if (await this.mutate(action, this.path() + '/payments/' + encodeURIComponent(id))) {
      this.query.set('');
      void this.detail.load();
    }
  }

  async stop(): Promise<void> {
    if (await this.mutate('DELETE', this.path())) this.closed.emit();
  }

  private path(): string { return '/reimbursements/' + encodeURIComponent(this.group() ?? ''); }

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
