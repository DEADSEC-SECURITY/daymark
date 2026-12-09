import { Component, inject, input, output } from '@angular/core';
import { CategorySymbol } from './category-symbol';
import { PreviewStore } from './preview-store';
import { canTrackReimbursement, dateLabel, money, monthName, type Profile, type Transaction } from './finance';

@Component({
  selector: 'daymark-transaction-table',
  imports: [CategorySymbol],
  template: `
    @if (rows().length) {
      <div class="table-frame">
        <table class="data-table transaction-table" [class.detail-open]="!!selected()" [attr.aria-label]="label()">
          <thead><tr>
            @if (selectingPurchases()) { <th scope="col" class="transaction-check"><span class="sr-only">Select purchase</span></th> }
            <th scope="col">Merchant</th><th scope="col" class="account-col">Account</th>
            <th scope="col" class="date-col">Date</th><th scope="col" class="table-number">Amount</th>
            @if (target()) { <th scope="col" class="table-number transaction-conversion">In {{ target() }}</th> }
          </tr></thead>
          <tbody>
            @for (row of rows(); track row.id; let index = $index) {
              @if (grouped() && (!index || rows()[index - 1].date.slice(0, 7) !== row.date.slice(0, 7))) {
                <tr class="month-row"><th [attr.colspan]="4 + (target() ? 1 : 0) + (selectingPurchases() ? 1 : 0)"
                  scope="colgroup">{{ monthName(row.date) }}</th></tr>
              }
              <tr [class.selected-row]="selected() === row.id" (click)="picked.emit(row.id)">
                @if (selectingPurchases()) {
                  <td class="transaction-check" (click)="$event.stopPropagation()">
                    <input type="checkbox" [attr.aria-label]="'Select ' + row.merchant" [checked]="selectedPurchases().has(row.id)"
                      [disabled]="!canTrackReimbursement(row, profile().categories)" (change)="purchaseToggled.emit(row)">
                  </td>
                }
                <td>
                  <button type="button" class="merchant-button" [attr.aria-label]="'View ' + row.merchant + ' transaction details'"
                    [attr.aria-pressed]="selected() ? selected() === row.id : null"
                    (click)="$event.stopPropagation(); picked.emit(row.id)">
                    @let entry = category(row);
                    <daymark-category-symbol [category]="entry" [size]="20" />
                    <span><strong>{{ row.merchant }}</strong>
                      <small>{{ entry?.name ?? 'Uncategorized' }}
                        @if (row.pending && showPending()) { <span class="pill">Pending</span> }
                        @if (row.refund; as refund) {
                          <span class="pill" [class.notice]="refund.status === 'due' || refund.status === 'possible'"
                            [class.done]="refund.status === 'refunded' || refund.status === 'linked'">{{ refundLabel(row) }}</span>
                        }
                        @if (row.reimbursement; as link) {
                          <span class="pill" [class.notice]="link.status === 'due' || link.status === 'possible'"
                            [class.done]="link.status === 'reimbursed' || link.status === 'linked'">{{ reimbursementLabel(row) }}</span>
                        }
                      </small>
                      <small class="transaction-compact-date">{{ dateLabel(row.date) }}</small>
                    </span>
                  </button>
                </td>
                <td class="account-col">{{ accountName(row) }}</td>
                <td class="date-col">{{ dateLabel(row.date) }}</td>
                <td class="amount table-number" [class.inflow]="row.amount > 0">
                  {{ money(row.amount, true, row.currency) }}
                  @if (target()) { <small class="transaction-conversion-mobile">{{ converted(row) }}</small> }
                </td>
                @if (target()) { <td class="table-number transaction-conversion">{{ converted(row) }}</td> }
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
  readonly target = inject(PreviewStore).primaryCurrency;
  readonly profile = input.required<Profile>();
  readonly rows = input.required<Transaction[]>();
  readonly selected = input<string | null>(null);
  readonly label = input('Transactions');
  readonly showPending = input(true);
  readonly grouped = input(false);
  readonly selectingPurchases = input(false);
  readonly selectedPurchases = input<ReadonlySet<string>>(new Set());
  readonly purchaseToggled = output<Transaction>();
  readonly picked = output<string>();
  readonly dateLabel = dateLabel;
  readonly money = money;
  readonly monthName = monthName;
  readonly canTrackReimbursement = canTrackReimbursement;

  converted(row: Transaction): string {
    const value = row.displayValue;
    return value && value.currency === this.target() ? money(value.amount, true, value.currency) : '—';
  }

  reimbursementLabel(row: Transaction): string {
    const link = row.reimbursement;
    if (!link) return '';
    if (link.role === 'possible') return 'Possible repayment';
    if (link.role === 'payment') return 'Repayment';
    if (link.status === 'due') return 'Reimbursement due ' + money(link.remaining ?? 0, false, row.currency);
    return link.status === 'reimbursed' ? 'Reimbursed' : 'Reimbursement';
  }

  refundLabel(row: Transaction): string {
    const refund = row.refund;
    if (refund?.status === 'due') return 'Refund due ' + money(refund.remaining ?? 0, false, row.currency);
    return refund ? {paused: 'Refund paused', refunded: 'Refunded', linked: 'Refund', possible: 'Possible refund'}[refund.status] : '';
  }

  category(row: Transaction) {
    return this.profile().categories.find((entry) => entry.id === row.categoryId);
  }

  accountName(row: Transaction): string {
    return this.profile().accounts.find((entry) => entry.id === row.accountId)?.name ?? 'Account';
  }
}
