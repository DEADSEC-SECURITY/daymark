import { Component, input, output } from '@angular/core';
import { CategorySymbol } from './category-symbol';
import { dateLabel, money, type Profile, type Transaction } from './finance';

@Component({
  selector: 'daymark-transaction-table',
  imports: [CategorySymbol],
  template: `
    @if (rows().length) {
      <div class="table-frame">
        <table class="data-table transaction-table" [class.detail-open]="!!selected()" [attr.aria-label]="label()">
          <thead><tr><th scope="col">Merchant</th><th scope="col" class="account-col">Account</th>
            <th scope="col" class="date-col">Date</th><th scope="col" class="table-number">Amount</th></tr></thead>
          <tbody>
            @for (row of rows(); track row.id) {
              <tr [class.selected-row]="selected() === row.id" (click)="picked.emit(row.id)">
                <td>
                  <button type="button" class="merchant-button" [attr.aria-label]="'View ' + row.merchant + ' transaction details'"
                    [attr.aria-pressed]="selected() ? selected() === row.id : null"
                    (click)="$event.stopPropagation(); picked.emit(row.id)">
                    @let entry = category(row);
                    <daymark-category-symbol [category]="entry" [size]="20" />
                    <span><strong>{{ row.merchant }}</strong>
                      <small>{{ entry?.name ?? 'Uncategorized' }}@if (row.pending && showPending()) { · Pending }
                      </small>
                      <small class="transaction-compact-date">{{ dateLabel(row.date) }}</small>
                    </span>
                  </button>
                </td>
                <td class="account-col">{{ accountName(row) }}</td>
                <td class="date-col">{{ dateLabel(row.date) }}</td>
                <td class="amount table-number" [class.inflow]="row.amount > 0">{{ money(row.amount, true, row.currency) }}</td>
              </tr>
            }
          </tbody>
        </table>
      </div>
    } @else {
      <p class="empty">No transactions match these filters.</p>
    }
  `,
})
export class TransactionTable {
  readonly profile = input.required<Profile>();
  readonly rows = input.required<Transaction[]>();
  readonly selected = input<string | null>(null);
  readonly label = input('Transactions');
  readonly showPending = input(true);
  readonly picked = output<string>();
  readonly dateLabel = dateLabel;
  readonly money = money;

  category(row: Transaction) {
    return this.profile().categories.find((entry) => entry.id === row.categoryId);
  }

  accountName(row: Transaction): string {
    return this.profile().accounts.find((entry) => entry.id === row.accountId)?.name ?? 'Account';
  }
}
