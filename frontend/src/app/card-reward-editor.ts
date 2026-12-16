import { CategorySelect } from './category-select';
import { FormSelect } from './form-select';
import { DatePipe } from '@angular/common';
import { Component, computed, effect, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { rewardRateLabel, type CardRewards, type RewardsTerms } from './card-rewards';
import { categoryLabel, formatDecimal, money, type Account } from './finance';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { errorText, minor } from './workflow-tools';

interface RewardDraft {
  unit: RewardsTerms['unit'];
  baseRate: string;
  pointValue: string;
  balance: string;
  categoryRates: {categoryId: string; rate: string}[];
  terms: string;
  recommend: boolean;
}

@Component({
  selector: 'daymark-card-reward-editor',
  imports: [CategorySelect, FormSelect, DatePipe, FormsModule, Icon],
  template: `
    <section class="card-reward-editor" aria-labelledby="account-rewards-title">
      <header class="panel-heading">
        <h3 id="account-rewards-title">Card rewards</h3>
        @if (!draft()) {
          <button type="button" class="text-action" [disabled]="!canEdit()" (click)="edit()">
            <svg [lucideIcon]="saved() ? 'edit' : 'plus'"></svg>{{ saved() ? 'Edit rewards' : 'Add rewards' }}
          </button>
        }
      </header>
      @if (draft(); as form) {
        <form #rewardsForm="ngForm" class="form-stack" (ngSubmit)="save(form)">
          <div class="form-pair reward-pair">
            <label class="workflow-field">Reward type
              <daymark-select>
                <select name="unit" [ngModel]="form.unit" (ngModelChange)="changeUnit(form, $event)">
                  <option value="cash">Cash back</option><option value="points">Points or miles</option>
                </select>
              </daymark-select>
            </label>
            <label>{{ form.unit === 'cash' ? 'Base cash back (%)' : 'Base points per currency unit' }}
              <input name="baseRate" [(ngModel)]="form.baseRate" required inputmode="decimal" placeholder="1.5" maxlength="6">
            </label>
          </div>
          @if (form.unit === 'points') {
            <label>Estimated value per point (¢)
              <input name="pointValue" [(ngModel)]="form.pointValue" inputmode="decimal" placeholder="Optional" maxlength="6"
                aria-describedby="point-value-help">
            </label>
            <p class="secondary" id="point-value-help">Enter a value to include this card in recommendations.</p>
          }
          <fieldset class="reward-rates">
            <legend>Category rates</legend>
            @for (rule of form.categoryRates; track $index; let index = $index) {
              <div class="reward-rule">
                <label class="workflow-field">Category
                  <daymark-category-select [label]="'Reward category ' + (index + 1)" placeholder="Choose a category" [groups]="true"
                    [categories]="categories()" [unavailable]="takenCategories(form, index)" [(value)]="rule.categoryId" />
                </label>
                <label>{{ form.unit === 'cash' ? 'Rate (%)' : 'Points per unit' }}
                  <input [name]="'rate-' + index" [(ngModel)]="rule.rate" inputmode="decimal" required maxlength="6">
                </label>
                <button class="icon-button delete-icon" type="button" [attr.aria-label]="'Remove reward rate ' + (index + 1)"
                  (click)="form.categoryRates.splice(index, 1)"><svg lucideIcon="delete"></svg></button>
              </div>
            }
            <button class="text-action" type="button" [disabled]="form.categoryRates.length >= rateLimit() || saving()"
              (click)="form.categoryRates.push({categoryId: '', rate: ''})"><svg lucideIcon="plus"></svg>Add category rate</button>
          </fieldset>
          <label>{{ form.unit === 'cash' ? 'Cash reward balance (' + (account().currency ?? 'USD') + ')' : 'Points or miles balance' }}
            <input name="balance" [(ngModel)]="form.balance" inputmode="decimal" placeholder="Optional · enter manually" maxlength="11">
          </label>
          <label>Reward terms
            <textarea name="terms" [(ngModel)]="form.terms" rows="2" maxlength="400" placeholder="Optional · caps, activation, or issuer terms"></textarea>
          </label>
          <label class="check-line"><input type="checkbox" name="recommend" [(ngModel)]="form.recommend"> Include this card in recommendations</label>
          <div class="inline-actions">
            <button class="button primary" type="submit" [disabled]="saving() || !rewardsForm.valid || missingCategory(form)">Save rewards</button>
            <button class="button" type="button" [disabled]="saving()" (click)="cancel()">Cancel</button>
          </div>
        </form>
      } @else if (saved(); as rewards) {
        <dl class="reward-summary">
          <div><dt>Base rate</dt><dd>{{ rateLabel(rewards.baseRate, rewards.unit) }}</dd></div>
          @for (rule of rewards.categoryRates; track rule.categoryId) {
            <div><dt>{{ categoryName(rule.categoryId) }}</dt><dd>{{ rateLabel(rule.rate, rewards.unit) }}</dd></div>
          }
          @if (rewards.balance !== null) {
            <div><dt>Manual reward balance<small>Recorded {{ rewards.balanceUpdatedAt | date:'mediumDate' }}</small></dt>
              <dd>{{ rewards.unit === 'cash' ? money(rewards.balance, false, account().currency) : pointsBalance(rewards.balance) }}</dd></div>
          }
        </dl>
        @if (rewards.terms) { <p class="secondary reward-terms">{{ rewards.terms }}</p> }
        @if (!rewards.recommend) { <p class="secondary">Excluded from card recommendations.</p> }
      } @else if (loading()) {
        <p class="secondary" role="status">Loading card rewards…</p>
      } @else if (!error()) {
        <p class="secondary">Add the rates from your issuer to compare this card on the Overview.</p>
      }
      @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
      @if (error() && !canEdit()) { <button type="button" class="text-action" (click)="retry()">Retry</button> }
      <p class="change-status" role="status">{{ status() }}</p>
    </section>
  `,
})
export class CardRewardEditor {
  readonly account = input.required<Account>();
  private readonly store = inject(PreviewStore);
  private readonly snapshot = signal<{profile: string; account: string; rewards: CardRewards | null} | null>(null);
  readonly saved = computed(() => {
    const account = this.account().id;
    if (!this.store.live) return this.store.sampleRewards()[account] ?? null;
    const result = this.snapshot();
    return result?.account === account && result.profile === this.store.activeId() ? result.rewards : null;
  });
  readonly categories = computed(() => this.store.profile().categories.filter(category => category.kind === 'expense'));
  readonly rateLimit = computed(() => Math.min(50, this.categories().length));
  readonly draft = signal<RewardDraft | null>(null);
  readonly loading = signal(false);
  readonly canEdit = computed(() => !this.loading() && (!this.store.live || (this.snapshot()?.profile === this.store.activeId()
    && this.snapshot()?.account === this.account().id)));
  readonly saving = signal(false);
  readonly error = signal('');
  readonly status = signal('');
  readonly rateLabel = rewardRateLabel;
  readonly money = money;

  constructor() {
    effect(() => {
      const profile = this.store.activeId();
      const account = this.account().id;
      this.draft.set(null);
      this.saving.set(false);
      this.error.set('');
      this.status.set('');
      if (this.store.live && profile && this.store.isOwner()) void this.load(profile, account);
    });
  }

  private path(account: string): string { return '/accounts/' + encodeURIComponent(account) + '/rewards'; }

  private current(profile: string, account: string): boolean {
    return this.store.activeId() === profile && this.account().id === account && this.store.isOwner();
  }

  private async load(profile: string, account: string): Promise<void> {
    this.loading.set(true);
    this.error.set('');
    try {
      const rewards = await this.store.api.profile<CardRewards | null>(profile, 'GET', this.path(account));
      if (this.current(profile, account)) this.snapshot.set({profile, account, rewards});
    } catch (error) {
      if (this.current(profile, account)) this.error.set(errorText(error));
    } finally {
      if (this.current(profile, account)) this.loading.set(false);
    }
  }

  retry(): void { void this.load(this.store.activeId(), this.account().id); }

  categoryName(id: string): string { return categoryLabel(this.store.profile().categories, id); }
  /** Categories that already have a rate on another row. */
  takenCategories(form: RewardDraft, index: number): string[] {
    return form.categoryRates.filter((rule, position) => position !== index && rule.categoryId).map(rule => rule.categoryId);
  }
  missingCategory(form: RewardDraft): boolean { return form.categoryRates.some(rule => !rule.categoryId); }

  pointsBalance(value: number): string { return formatDecimal(value / 100) + ' pts'; }

  edit(): void {
    this.error.set('');
    this.status.set('');
    const saved = this.saved();
    const field = (value: number | null | undefined) => value == null ? '' : String(value / 100);
    this.draft.set({unit: saved?.unit ?? 'cash', baseRate: field(saved?.baseRate), pointValue: field(saved?.pointValue),
      balance: field(saved?.balance), terms: saved?.terms ?? '', recommend: saved?.recommend ?? true,
      categoryRates: saved?.categoryRates.filter(rule => this.categories().some(category => category.id === rule.categoryId))
        .map(rule => ({categoryId: rule.categoryId, rate: field(rule.rate)})) ?? []});
  }

  changeUnit(form: RewardDraft, unit: RewardDraft['unit']): void {
    this.draft.set({...form, unit, baseRate: '', pointValue: '', balance: '',
      categoryRates: form.categoryRates.map(rule => ({...rule, rate: ''}))});
  }

  cancel(): void { this.draft.set(null); this.error.set(''); }

  async save(form: RewardDraft): Promise<void> {
    const profile = this.store.activeId();
    const account = this.account().id;
    if (this.saving() || !this.current(profile, account)) return;
    this.saving.set(true);
    this.error.set('');
    try {
      const rate = (value: string) => {
        const parsed = minor(value);
        if (parsed < 0 || parsed > 10000) throw new Error('Enter reward rates between 0 and 100.');
        return parsed;
      };
      const pointValue = form.unit === 'points' && form.pointValue.trim() ? rate(form.pointValue) : null;
      if (pointValue === 0) throw new Error('Enter a positive point value or leave it blank.');
      const balance = form.balance.trim() ? minor(form.balance) : null;
      if (balance !== null && balance < 0) throw new Error('Enter a nonnegative reward balance.');
      const rewards = await this.store.saveCardRewards(profile, account, {unit: form.unit, baseRate: rate(form.baseRate),
        pointValue, balance, terms: form.terms.trim(), recommend: form.recommend,
        categoryRates: form.categoryRates.map(rule => ({categoryId: rule.categoryId, rate: rate(rule.rate)}))});
      if (this.current(profile, account)) {
        this.snapshot.set({profile, account, rewards});
        this.draft.set(null);
        this.status.set('Card rewards saved.');
      }
    } catch (error) {
      if (this.current(profile, account)) this.error.set(errorText(error));
    } finally {
      if (this.current(profile, account)) this.saving.set(false);
    }
  }
}
