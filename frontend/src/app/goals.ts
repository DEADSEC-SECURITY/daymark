import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { type Account, money } from './finance';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { Modal, PageTitle } from './ui';
import { dayLabel, errorText, minor, WorkflowResource } from './workflow-tools';

interface Goal { id: string; name: string; currency: string; target: number; deadline: string | null;
  allocations: Record<string, number>; saved: number }

@Component({
  selector: 'daymark-goals',
  imports: [Icon, Modal, PageTitle],
  template: `
    <daymark-page-title title="Savings goals">
      @if (store.live && store.isOwner()) {
        <button class="button primary" type="button" (click)="open()"><svg lucideIcon="plus"></svg>Add goal</button>
      }
    </daymark-page-title>
    @if (resource.error()) { <p class="form-error" role="alert">{{ resource.error() }}</p> }
    @if (resource.status()) { <p role="status" class="status-note">{{ resource.status() }}</p> }
    <section class="panel workflow-panel">
      @if (resource.loading()) { <p class="empty" role="status">Loading goals…</p> }
      @if (!resource.loading() || resource.data()) {
        <ul class="workflow-list goal-list">
          @for (goal of resource.data() ?? []; track goal.id) {
            <li>
              <div class="goal-copy">
                <div class="panel-heading"><h2>{{ goal.name }}</h2>
                  <strong class="amount">{{ money(goal.saved, false, goal.currency) }} <small>of {{ money(goal.target, false, goal.currency) }}</small></strong>
                </div>
                <progress [value]="goal.saved < goal.target ? goal.saved : goal.target" [max]="goal.target" [attr.aria-label]="goal.name + ' progress'"></progress>
                <p class="secondary">{{ goal.saved >= goal.target ? 'Target funded' : money(goal.target - goal.saved, false, goal.currency) + ' remaining' }}
                  @if (goal.deadline) { · Target {{ date(goal.deadline) }} }
                </p>
                @if (fundingGap(goal)) { <p class="secondary">One or more funding accounts have fallen below their allocations.</p> }
              </div>
              @if (store.isOwner()) {
                <button class="icon-button" type="button" [attr.aria-label]="'Edit ' + goal.name" (click)="open(goal)"><svg lucideIcon="edit"></svg></button>
              }
            </li>
          } @empty { <li class="empty">{{ store.live ? 'Create a goal and set aside part of a linked account’s balance.' : 'Sign in to create savings goals with linked accounts.' }}</li> }
        </ul>
      }
    </section>
    @if (editor(); as goal) {
      <daymark-modal [title]="goal.id ? 'Edit savings goal' : 'Add savings goal'" (dismissed)="editor.set(null)">
        <form #formElement class="form-stack workflow-form" (submit)="save($event, formElement, goal)">
          <label class="workflow-field">Goal name<input name="name" required maxlength="100" [value]="goal.name"></label>
          <div class="form-pair">
            <label class="workflow-field">Target amount<input name="target" required inputmode="decimal" [value]="goal.target ? (goal.target / 100).toFixed(2) : ''"></label>
            <label class="workflow-field">Target date<input name="deadline" type="date" [value]="goal.deadline ?? ''"></label>
          </div>
          <label class="workflow-field">Currency <select [value]="currency()" (change)="currency.set($any($event.target).value)">
            @for (code of currencies(); track code) { <option [value]="code">{{ code }}</option> }
          </select></label>
          <fieldset class="workflow-fieldset"><legend>Account allocations</legend>
            <p class="secondary">Set aside part of a balance for this goal. The money stays in the account.</p>
            @for (account of accounts(); track account.id) {
              <label class="allocation-row">
                <span>{{ account.name }}<small>{{ money(available(account, goal.id), false, currency()) }} available</small></span>
                <input inputmode="decimal" [name]="'allocation-' + account.id" [value]="goal.allocations[account.id] ? (goal.allocations[account.id] / 100).toFixed(2) : ''">
              </label>
            } @empty { <p class="secondary">No funding accounts in this currency.</p> }
          </fieldset>
          @if (editorError() || resource.error()) { <p class="form-error" role="alert">{{ editorError() || resource.error() }}</p> }
          <div class="modal-actions">
            @if (goal.id) {
              @if (confirmRemove()) { <button class="button danger" type="button" [disabled]="resource.saving()" (click)="remove(goal)">Confirm removal</button> }
              @else { <button class="text-action" type="button" (click)="confirmRemove.set(true)">Remove goal</button> }
            }
            <button class="button primary" type="submit" [disabled]="resource.saving()">Save goal</button>
          </div>
        </form>
      </daymark-modal>
    }
  `,
})
export default class Goals {
  readonly store = inject(PreviewStore);
  readonly resource = new WorkflowResource<Goal[]>(this.store, () => '/goals');
  readonly editor = signal<Goal | null>(null);
  readonly editorError = signal('');
  readonly currency = signal('USD');
  readonly confirmRemove = signal(false);
  readonly money = money;
  readonly date = dayLabel;
  private readonly assets = computed(() => this.store.profile().accounts.filter(account => !['credit', 'loan'].includes(account.kind)));
  readonly currencies = computed(() => [...new Set([this.currency(), ...this.assets().map(account => account.currency ?? 'USD')])].sort());
  readonly accounts = computed(() => this.assets().filter(account => (account.currency ?? 'USD') === this.currency()));

  constructor() {
    effect(() => {
      this.store.activeId();
      this.editor.set(null);
      this.resource.status.set('');
      untracked(() => void this.resource.load());
    });
  }

  private reserved(id: string, exclude = ''): number {
    return (this.resource.data() ?? []).reduce((sum, goal) => sum + (goal.id === exclude ? 0 : goal.allocations[id] ?? 0), 0);
  }

  available(account: Account, goalId: string): number {
    return Math.max(0, (account.balance ?? 0) - this.reserved(account.id, goalId));
  }

  fundingGap(goal: Goal): boolean {
    return Object.keys(goal.allocations).some(id => {
      const account = this.assets().find(entry => entry.id === id);
      return !account || (account.balance ?? 0) < this.reserved(id);
    });
  }

  open(goal?: Goal): void {
    const currency = goal?.currency ?? this.assets()[0]?.currency ?? 'USD';
    this.currency.set(currency);
    this.editorError.set('');
    this.resource.error.set('');
    this.confirmRemove.set(false);
    this.editor.set(goal ?? {id: '', name: '', currency, target: 0, deadline: null, allocations: {}, saved: 0});
  }

  async save(event: Event, form: HTMLFormElement, goal: Goal): Promise<void> {
    event.preventDefault();
    this.editorError.set('');
    const data = new FormData(form);
    try {
      const allocations: Record<string, number> = {};
      for (const account of this.accounts()) {
        const value = String(data.get('allocation-' + account.id) ?? '').trim();
        if (value) allocations[account.id] = minor(value);
      }
      const target = minor(String(data.get('target')));
      if (target <= 0 || Object.values(allocations).some(amount => amount < 0)) {
        throw new Error('Use a positive target and nonnegative allocations.');
      }
      const ok = await this.resource.save(goal.id ? 'PUT' : 'POST', '/goals' + (goal.id ? '/' + goal.id : ''),
        { name: data.get('name'), target, deadline: data.get('deadline') || null, currency: this.currency(), allocations }, 'Goal saved.');
      if (ok) this.editor.set(null);
    } catch (error) { this.editorError.set(errorText(error)); }
  }

  async remove(goal: Goal): Promise<void> {
    if (await this.resource.save('DELETE', '/goals/' + goal.id, undefined, 'Goal removed.')) this.editor.set(null);
  }
}
