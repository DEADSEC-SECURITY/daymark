import { Component, computed, inject, input, output, signal } from '@angular/core';
import type { Account, CategoryKind } from './finance';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { Modal } from './ui';
import { dateKey, errorText, minor } from './workflow-tools';

@Component({
  selector: 'daymark-manual-account',
  imports: [Modal],
  template: `
    <daymark-modal title="Add manual account" (dismissed)="!saving() && closed.emit()">
      <form class="form-stack" (submit)="$event.preventDefault(); save(name.value, kind.value, currency.value, balance.value, date.value)">
        <p class="secondary">Track cash or an account by entering its activity yourself.</p>
        <label>Account name <input #name type="text" placeholder="e.g. Cash wallet" autocomplete="off" maxlength="120" required autofocus></label>
        <div class="manual-fields">
          <label>Type
            <select #kind>
              <option value="other">Cash / other</option>
              <option value="checking">Checking</option>
              <option value="savings">Savings</option>
              <option value="investment">Investment</option>
              <option value="crypto">Crypto</option>
            </select>
          </label>
          <label>Currency
            <input #currency value="USD" type="text" minlength="3" maxlength="3" pattern="[A-Za-z]{3}" autocomplete="off" autocapitalize="characters" required>
          </label>
          <label>Opening balance <input #balance value="0.00" type="text" inputmode="decimal" required></label>
          <label>Opening date <input #date type="date" [value]="today" min="1900-01-01" [max]="today" required></label>
        </div>
        <p class="secondary">Use the balance before any transactions you plan to enter from this date onward.</p>
        @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
        <div class="modal-actions">
          <button type="button" class="button" [disabled]="saving()" (click)="closed.emit()">Cancel</button>
          <button type="submit" class="button primary" [disabled]="saving()">{{ saving() ? 'Creating…' : 'Create account' }}</button>
        </div>
      </form>
    </daymark-modal>
  `,
})
export class ManualAccount {
  private readonly store = inject(PreviewStore);
  private readonly requestId = crypto.randomUUID();
  readonly today = dateKey();
  readonly saving = signal(false);
  readonly error = signal('');
  readonly closed = output<void>();
  readonly created = output<string>();

  async save(name: string, kind: string, currency: string, balance: string, date: string): Promise<void> {
    const profile = this.store.activeId();
    if (!profile || !this.store.isOwner() || this.saving()) return;
    this.error.set('');
    this.saving.set(true);
    try {
      if (!name.trim()) throw new Error('Enter an account name.');
      const account = await this.store.api.profile<Account>(profile, 'POST', '/accounts/manual', {
        request_id: this.requestId, name: name.trim(), kind, currency: currency.trim().toUpperCase(),
        opening_balance: minor(balance), opening_date: date,
      });
      if (profile !== this.store.activeId()) return;
      await this.store.refresh();
      if (profile === this.store.activeId()) this.created.emit(account.id);
    } catch (error) {
      this.error.set(errorText(error));
    } finally {
      this.saving.set(false);
    }
  }
}

type EntryKind = 'expense' | 'deposit' | 'withdrawal' | 'income';

@Component({
  selector: 'daymark-manual-entry',
  imports: [Icon],
  template: `
    <section class="manual-activity">
      @if (open()) {
        <h3>Record transaction</h3>
        <form class="form-stack" (submit)="$event.preventDefault(); save(description.value, amount.value, date.value, category.value, note.value)">
          <label>Description <input #description type="text" maxlength="120" autocomplete="off" required></label>
          <div class="manual-fields">
            <label>Type
              <select #type (change)="changeKind(type.value)">
                <option value="expense">Expense</option>
                <option value="deposit">Deposit</option>
                <option value="withdrawal">Withdrawal</option>
                <option value="income">Income</option>
              </select>
            </label>
            <label>Amount ({{ account().currency }}) <input #amount type="text" inputmode="decimal" placeholder="0.00" required></label>
            <label>Date <input #date type="date" [value]="today" min="1900-01-01" [max]="today" required></label>
            <label>Category
              <select #category [value]="''">
                <option value="">{{ kind() === 'deposit' || kind() === 'withdrawal' ? 'Default transfer' : 'Auto-assign' }}</option>
                @for (choice of categories(); track choice.id) {
                  <option [value]="choice.id">{{ choice.name }}</option>
                }
              </select>
            </label>
          </div>
          @if (kind() === 'deposit' || kind() === 'withdrawal') {
            <p class="secondary">Deposits and withdrawals update the balance and are excluded from cash flow.</p>
          }
          <label>Note (optional) <textarea #note rows="2" maxlength="2000"></textarea></label>
          @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
          <div class="inline-actions">
            <button type="submit" class="button primary" [disabled]="saving()">{{ saving() ? 'Saving…' : 'Save transaction' }}</button>
            <button type="button" class="button" [disabled]="saving()" (click)="open.set(false)">Cancel</button>
          </div>
        </form>
      } @else {
        <button type="button" class="button" (click)="start()"><svg lucideIcon="plus"></svg>Record transaction</button>
      }
      @if (status()) { <p class="secondary" role="status">{{ status() }}</p> }
    </section>
  `,
})
export class ManualEntry {
  private readonly store = inject(PreviewStore);
  private requestId = '';
  readonly account = input.required<Account>();
  readonly saved = output<void>();
  readonly today = dateKey();
  readonly open = signal(false);
  readonly saving = signal(false);
  readonly error = signal('');
  readonly status = signal('');
  readonly kind = signal<EntryKind>('expense');
  readonly categories = computed(() => {
    const kind = this.kind();
    const categoryKind: CategoryKind = kind === 'deposit' || kind === 'withdrawal' ? 'transfer' : kind;
    return this.store.categoryChoices().filter((category) => category.kind === categoryKind);
  });

  start(): void {
    this.requestId = crypto.randomUUID();
    this.kind.set('expense');
    this.error.set('');
    this.status.set('');
    this.open.set(true);
  }

  changeKind(value: string): void {
    if (value === 'expense' || value === 'deposit' || value === 'withdrawal' || value === 'income') this.kind.set(value);
  }

  async save(description: string, amount: string, date: string, categoryId: string, note: string): Promise<void> {
    const profile = this.store.activeId();
    if (!profile || !this.store.isOwner() || this.saving()) return;
    this.error.set('');
    this.saving.set(true);
    try {
      if (!description.trim()) throw new Error('Enter a description.');
      const value = minor(amount);
      if (value <= 0) throw new Error('Enter an amount greater than zero.');
      const path = '/accounts/' + encodeURIComponent(this.account().id) + '/manual-entries';
      await this.store.api.profile(profile, 'POST', path, {
        request_id: this.requestId, kind: this.kind(), date, amount: value, description: description.trim(),
        category_id: categoryId || null, note: note.trim(),
      });
      if (profile !== this.store.activeId()) return;
      await this.store.refresh();
      if (profile !== this.store.activeId()) return;
      this.open.set(false);
      this.status.set('Transaction recorded.');
      this.saved.emit();
    } catch (error) {
      this.error.set(errorText(error));
    } finally {
      this.saving.set(false);
    }
  }
}
