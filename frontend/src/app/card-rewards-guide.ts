import { Component, computed, effect, inject, input, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { bestCards, isCreditCard, rewardRateLabel, type RewardsOverview } from './card-rewards';
import { categoryLabel, normalizeMatch } from './finance';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { WorkflowResource } from './workflow-tools';

@Component({
  selector: 'daymark-card-rewards-guide',
  imports: [Icon, RouterLink],
  template: `
    <section class="panel card-guide" aria-labelledby="card-guide-title">
      <header class="panel-heading"><h2 id="card-guide-title">Which card should I use?</h2></header>
      @if (resource.loading()) {
        <p class="secondary" role="status">Loading card rewards…</p>
      } @else if (resource.error()) {
        <p class="form-error" role="alert">{{ resource.error() }}</p>
        <button type="button" class="text-action" (click)="resource.load()">Retry</button>
      } @else if (!cards().length) {
        <p class="secondary">Set up your card’s rates to see which earns the most in each category.</p>
        <a class="text-action" routerLink="/accounts" [queryParams]="{selected: accounts()[0]?.id}">
          Set up card rewards <svg lucideIcon="arrow-right"></svg>
        </a>
      } @else {
        <label class="search-field card-guide-search">
          <svg lucideIcon="search" aria-hidden="true"></svg><span class="sr-only">Search spending categories</span>
          <input type="search" [value]="query()" (input)="search($event)" placeholder="Search spending categories">
        </label>
        <p class="secondary card-guide-context">{{ query().trim() ? 'Matching categories' : ranked().length ? 'Top spending categories · Last 90 days' : 'Spending categories' }}</p>
        <ul class="card-guide-results">
          @for (row of visible(); track row.category.id) {
            <li>
              <strong>{{ row.category.name }}</strong>
              @if (row.winners.length) {
                @for (match of row.winners; track match.account.id) {
                  <div class="card-guide-match">
                    <a class="text-action" routerLink="/accounts" [queryParams]="{selected: match.account.id}">{{ match.account.name }}</a>
                    <span class="card-reward-rate">{{ rateLabel(match.rate, match.card.unit) }}{{ match.card.unit === 'cash' ? ' back' : '' }}</span>
                  </div>
                  @if (query().trim() && match.card.unit === 'points') {
                    <small>Est. {{ estimateLabel(match.score) }} back equivalent</small>
                  }
                  @if (query().trim() && match.card.terms) { <small class="reward-terms">{{ match.card.terms }}</small> }
                }
              } @else { <small>No eligible reward rate</small> }
            </li>
          } @empty { <li class="secondary">No spending categories match.</li> }
        </ul>
        @if (!query().trim() && choices().length > 4) {
          <button class="text-action card-guide-more" type="button" [attr.aria-expanded]="expanded()"
            (click)="expanded.update(value => !value)">{{ expanded() ? 'Show fewer' : 'Show all ' + choices().length }}</button>
        }
        <p class="secondary card-guide-note">Based on your saved rates. Issuer caps and purchase eligibility may vary.</p>
      }
    </section>
  `,
})
export class CardRewardsGuide {
  readonly currency = input.required<string>();
  private readonly store = inject(PreviewStore);
  readonly resource = new WorkflowResource<RewardsOverview>(this.store, () => '/card-rewards');
  readonly accounts = computed(() => this.store.profile().accounts.filter(isCreditCard));
  readonly cards = computed(() => {
    const ids = new Set(this.accounts().map(account => account.id));
    const rows = this.store.live ? this.resource.data()?.cards ?? [] : Object.values(this.store.sampleRewards());
    return rows.filter(row => ids.has(row.accountId));
  });
  readonly categories = computed(() => this.store.profile().categories.filter(category => category.kind === 'expense'));
  readonly ranked = computed(() => this.resource.data()?.topCategories[this.currency()] ?? []);
  readonly query = signal('');
  readonly expanded = signal(false);
  readonly rateLabel = rewardRateLabel;
  readonly choices = computed(() => {
    const categories = this.categories();
    const query = normalizeMatch(this.query());
    if (query) return categories.filter(category => normalizeMatch(categoryLabel(categories, category.id)).includes(query));
    const byId = new Map(categories.map(category => [category.id, category]));
    const ranked = this.ranked().flatMap(id => byId.get(id) ?? []);
    if (ranked.length) return ranked;
    return categories.filter(category => !category.group).slice(0, 10);
  });
  readonly visible = computed(() => this.choices().slice(0, this.query().trim() || this.expanded() ? undefined : 4)
    .map(category => ({ category, winners: bestCards(category, this.accounts(), this.cards()) })));

  constructor() {
    effect(() => {
      const profile = this.store.activeId();
      this.query.set('');
      this.expanded.set(false);
      if (this.store.live && profile && this.store.isOwner()) void this.resource.load();
    });
  }

  search(event: Event): void { this.query.set((event.target as HTMLInputElement).value); }

  estimateLabel(score: number): string {
    return new Intl.NumberFormat(undefined, {style: 'percent', maximumFractionDigits: 2}).format(score / 1_000_000);
  }
}
