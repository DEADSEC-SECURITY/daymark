import { CategorySelect, type CategoryChoice } from './category-select';
import { FormSelect } from './form-select';
import { Component, computed, inject, input, output, signal } from '@angular/core';
import { dateLabel, type Account, type CategoryKind, type Transaction } from './finance';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { Modal } from './ui';
import { dateKey, errorText, minor } from './workflow-tools';

@Component({
  selector: 'daymark-manual-account',
  imports: [FormSelect, Modal],
  template: `
    <daymark-modal [title]="liabilityOnly() ? 'Add debt account' : 'Add manual account'" (dismissed)="!saving() && closed.emit()">
      <form class="form-stack" (submit)="$event.preventDefault(); save(name.value, kind.value, currency.value, balance.value, date.value)">
        <label>Account name <input #name type="text" [placeholder]="liabilityOnly() ? 'e.g. Auto loan' : 'e.g. Cash wallet'" autocomplete="off" maxlength="120" required autofocus></label>
        <div class="manual-fields">
          <label>Type
            <daymark-select>
              <select #kind (change)="accountKind.set(kind.value)">
                @if (!liabilityOnly()) {
                  <option value="other" selected>Cash / other</option>
                  <option value="checking">Checking</option>
                  <option value="savings">Savings</option>
                  <option value="investment">Investment</option>
                  <option value="crypto">Crypto</option>
                }
                <option value="credit" [selected]="liabilityOnly()">Credit card</option>
                <option value="loan">Loan or line of credit</option>
              </select>
            </daymark-select>
          </label>
          <label>Currency
            <daymark-select>
              <select #currency required>
                @for (option of currencies; track option.code) {
                  <option [value]="option.code" [selected]="option.code === 'USD'">{{ option.label }}</option>
                }
              </select>
            </daymark-select>
          </label>
          <label>{{ liabilityOnly() || liability() ? 'Balance owed' : accountKind() === 'investment' ? 'Opening cash balance' : 'Opening balance' }} <input #balance value="0.00" type="text" inputmode="decimal" required></label>
          <label>Opening date <input #date type="date" [value]="today" min="1900-01-01" [max]="today" required></label>
        </div>
        <p class="secondary">{{ liabilityOnly() || liability() ? 'Enter a positive amount for the balance you owe.'
          : accountKind() === 'investment' ? 'Enter uninvested cash. You can add your existing holdings after creating the account.'
          : 'Use the balance before any transactions you plan to enter from this date onward.' }}</p>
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
  readonly currencies = manualCurrencies;
  readonly today = dateKey();
  readonly liabilityOnly = input(false);
  readonly accountKind = signal('other');
  readonly liability = computed(() => this.accountKind() === 'credit' || this.accountKind() === 'loan');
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

const currencyNames = new Intl.DisplayNames('en', {type: 'currency'});
export const manualCurrencies = Intl.supportedValuesOf('currency').map(code => ({
  code, label: `${code} · ${currencyNames.of(code)}`,
}));

type EntryKind = 'expense' | 'deposit' | 'withdrawal' | 'income';

@Component({
  selector: 'daymark-manual-entry',
  imports: [CategorySelect, FormSelect, Icon],
  template: `
    <section class="manual-activity">
      @if (open()) {
        <h3>Record transaction</h3>
        <form class="form-stack" (submit)="$event.preventDefault(); save(description.value, amount.value, date.value, categoryId(), note.value)">
          <label>Description <input #description type="text" maxlength="120" autocomplete="off" required></label>
          <div class="manual-fields">
            <label>Type
              <daymark-select>
                <select #type (change)="changeKind(type.value)">
                  <option value="expense">{{ liability() ? 'Charge or interest' : 'Expense' }}</option>
                  <option value="deposit">{{ liability() ? 'Payment' : 'Deposit' }}</option>
                  <option value="withdrawal">{{ liability() ? 'Balance increase' : 'Withdrawal' }}</option>
                  <option value="income">{{ liability() ? 'Refund or credit' : 'Income' }}</option>
                </select>
              </daymark-select>
            </label>
            <label>Amount ({{ account().currency }}) <input #amount type="text" inputmode="decimal" placeholder="0.00" required></label>
            <label>Date <input #date type="date" [value]="today" min="1900-01-01" [max]="today" required></label>
            <label>Category
              <daymark-category-select [categories]="categories()" [choices]="automatic()" [(value)]="categoryId" />
            </label>
          </div>
          @if (kind() === 'deposit' || kind() === 'withdrawal') {
            <p class="secondary">{{ liability() ? 'Payments and balance increases update what you owe and count as transfers.' : 'Deposits and withdrawals update the balance and are excluded from cash flow.' }}</p>
          }
          <label><span>Note <small>· Optional</small></span> <textarea #note rows="2" maxlength="2000"></textarea></label>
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
  readonly liability = computed(() => this.account().kind === 'credit' || this.account().kind === 'loan');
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
  readonly categoryId = signal('');
  /** Leaving the category to Daymark: transfers get the default transfer category, everything else is matched by rules. */
  readonly automatic = computed<CategoryChoice[]>(() => [{value: '', icon: 'sparkles',
    label: this.kind() === 'deposit' || this.kind() === 'withdrawal' ? 'Default transfer' : 'Auto-assign'}]);

  start(): void {
    this.requestId = crypto.randomUUID();
    this.kind.set('expense');
    this.categoryId.set('');
    this.error.set('');
    this.status.set('');
    this.open.set(true);
  }

  changeKind(value: string): void {
    if (value !== 'expense' && value !== 'deposit' && value !== 'withdrawal' && value !== 'income') return;
    this.kind.set(value);
    // The categories on offer depend on the type, so an earlier choice no longer applies.
    this.categoryId.set('');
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

@Component({
  selector: 'daymark-manual-amount-editor',
  imports: [Modal],
  template: `
    <daymark-modal title="Edit transaction amount" [context]="row().merchant + ' · ' + date(row().date, true)"
      (dismissed)="!saving() && closed.emit()">
      <form class="form-stack" data-defer-pwa-update (submit)="$event.preventDefault(); save(amount.value)">
        <label>Amount ({{ row().currency }})
          <input #amount type="text" inputmode="decimal" maxlength="11" [value]="initialAmount()" required autofocus>
        </label>
        <p class="secondary">This updates the account balance from the transaction date onward.</p>
        @if (confirmRemove()) {
          <p role="alert">Delete this transaction and reverse its effect on the account balance?</p>
        }
        @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
        <div class="modal-actions">
          @if (confirmRemove()) {
            <button type="button" class="button" [disabled]="saving()" (click)="confirmRemove.set(false)">Keep transaction</button>
            <button type="button" class="button danger" [disabled]="saving()" (click)="remove()">Delete transaction</button>
          } @else {
            <button type="button" class="text-action danger-action" [disabled]="saving()" (click)="confirmRemove.set(true)">Delete transaction</button>
            <button type="button" class="button" [disabled]="saving()" (click)="closed.emit()">Cancel</button>
            <button type="submit" class="button primary" [disabled]="saving()">{{ saving() ? 'Saving…' : 'Save amount' }}</button>
          }
        </div>
      </form>
    </daymark-modal>
  `,
})
export class ManualAmountEditor {
  private readonly store = inject(PreviewStore);
  readonly row = input.required<Transaction>();
  readonly date = dateLabel;
  readonly initialAmount = computed(() => (Math.abs(this.row().amount) / 100).toFixed(2));
  readonly saving = signal(false);
  readonly error = signal('');
  readonly closed = output<void>();
  readonly saved = output<Omit<Transaction, 'icon'>>();
  readonly removed = output<void>();
  readonly confirmRemove = signal(false);

  async save(value: string): Promise<void> {
    const profile = this.store.activeId();
    const row = this.row();
    if (this.confirmRemove() || this.saving() || !profile || !this.store.isOwner() || !row.canEditAmount) return;
    this.error.set('');
    this.saving.set(true);
    try {
      const amount = minor(value);
      if (amount <= 0) throw new Error('Enter an amount greater than zero.');
      const path = '/accounts/' + encodeURIComponent(row.accountId) + '/manual-entries/' + encodeURIComponent(row.id);
      const response = await this.store.api.profile<{transaction: Omit<Transaction, 'icon'>}>(profile, 'PATCH', path, {amount});
      if (profile === this.store.activeId()) this.saved.emit(response.transaction);
    } catch (error) {
      this.error.set(errorText(error));
    } finally {
      this.saving.set(false);
    }
  }

  async remove(): Promise<void> {
    const profile = this.store.activeId();
    const row = this.row();
    if (!this.confirmRemove() || this.saving() || !profile || !this.store.isOwner() || !row.canEditAmount) return;
    this.error.set('');
    this.saving.set(true);
    try {
      const path = '/accounts/' + encodeURIComponent(row.accountId) + '/manual-entries/' + encodeURIComponent(row.id);
      await this.store.api.profile(profile, 'DELETE', path);
      if (profile === this.store.activeId()) this.removed.emit();
    } catch (error) {
      this.error.set(errorText(error));
    } finally {
      this.saving.set(false);
    }
  }
}
