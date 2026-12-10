import { Component, computed, effect, inject, input, signal, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';
import { dateLabel, type Transaction } from './finance';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import {
  claimStep, timeLeft, warrantyFileUrl, warrantyState, type Warranty, type WarrantyState, type WarrantyTransaction,
} from './warranty-data';
import { WarrantyEditor } from './warranty-editor';
import { dateKey, WorkflowResource } from './workflow-tools';

@Component({
  selector: 'daymark-transaction-warranty',
  imports: [Icon, RouterLink, WarrantyEditor],
  template: `
    @if (linked().length || canAdd()) {
      <section class="transaction-warranty" aria-label="Warranty">
        <h3>Warranty</h3>
        @for (entry of linked(); track entry.id) {
          <a class="warranty-link" routerLink="/warranties" [queryParams]="{warranty: entry.id}">
            <span class="warranty-thumb" aria-hidden="true">
              @if (entry.photo) { <img [src]="photo(entry)" alt="" loading="lazy"> } @else { <svg lucideIcon="package"></svg> }
            </span>
            <span class="account-name"><strong>{{ entry.name }}</strong><small>{{ coverage(entry) }}</small></span>
            @if (claim(entry); as step) {
              <span class="pill" [class.notice]="step.stage === 'open'" [class.done]="step.stage === 'settled'">{{ step.label }}</span>
            } @else {
              <span class="pill" [class.notice]="state(entry) === 'ending'" [class.done]="state(entry) === 'active'">{{ labels[state(entry)] }}</span>
            }
            <svg lucideIcon="chevron-right" aria-hidden="true"></svg>
          </a>
        }
        @if (resource.error()) {
          <p class="form-error" role="alert">{{ resource.error() }} <button class="text-action" type="button" (click)="resource.load()">Retry</button></p>
        } @else if (canAdd()) {
          @if (linked().length) {
            <button class="text-action" type="button" (click)="adding.set(true)"><svg lucideIcon="plus"></svg>Add another product</button>
          } @else {
            <button class="button warranty-dashed" type="button" (click)="adding.set(true)"><svg lucideIcon="plus"></svg>Add warranty</button>
            <p class="secondary warranty-hint">Starts a warranty with this purchase’s date, store, price and receipt filled in.</p>
          }
        }
      </section>
    }
    @if (adding()) {
      <daymark-warranty-editor [purchase]="purchase()" (closed)="finish()" (saved)="finish()" />
    }
  `,
  styleUrl: './warranties.css',
})
export class TransactionWarranty {
  private readonly store = inject(PreviewStore);
  readonly row = input.required<Transaction>();
  private readonly transactionId = computed(() => this.row().id);
  readonly resource = new WorkflowResource<Warranty[]>(this.store, () => '/warranties');
  readonly adding = signal(false);
  readonly today = dateKey();
  readonly labels: Record<WarrantyState, string> = {active: 'Active', ending: 'Ending soon', expired: 'Expired'};
  readonly linked = computed(() => (this.resource.data() ?? []).filter(entry => entry.transaction?.id === this.transactionId()));
  /** Warranties start from money spent, so income and transfers only show ones already linked. */
  readonly canAdd = computed(() => this.row().amount < 0 && !this.row().transfer && this.resource.data() !== null);
  readonly purchase = computed<WarrantyTransaction>(() => {
    const row = this.row();
    return {
      id: row.id, date: row.date, merchant: row.merchant, amount: row.amount, currency: row.currency ?? 'USD',
      account: this.store.profile().accounts.find(account => account.id === row.accountId)?.name ?? 'Account', photos: [],
    };
  });

  constructor() {
    effect(() => {
      this.transactionId();
      this.store.activeId();
      untracked(() => {
        this.adding.set(false);
        void this.resource.load();
      });
    });
  }

  state(entry: Warranty): WarrantyState {
    return warrantyState(entry, this.today);
  }

  /** The claim on this warranty, when there is one. */
  claim(entry: Warranty) {
    const step = claimStep(entry.claimStatus);
    return step.stage === 'none' ? null : step;
  }

  coverage(entry: Warranty): string {
    if (!entry.expiresOn) return 'Lifetime warranty';
    const verb = this.state(entry) === 'expired' ? 'Ended ' : 'Covered until ';
    return verb + dateLabel(entry.expiresOn, true) + ' · ' + timeLeft(entry, this.today);
  }

  photo(entry: Warranty): string {
    return warrantyFileUrl(this.store.activeId(), entry.id, entry.photo!);
  }

  finish(): void {
    this.adding.set(false);
    void this.resource.load();
  }
}
