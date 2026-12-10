import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';
import { dateLabel, money } from './finance';
import { FormSelect } from './form-select';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import {
  countryName, currentTaxYear, estimateLabels, incomeLabels, periodLabel, sampleTaxSummary, taxYearLabel,
  type EstimateInput, type EstimateScenario, type GainTerm, type PlaceSummary, type TaxEstimate, type TaxItem,
  type TaxItems, type TaxSection, type TaxSummary,
} from './tax-data';
import { Modal, PageTitle } from './ui';
import { WorkflowResource, errorText, minor } from './workflow-tools';

const wordList = new Intl.ListFormat('en', {type: 'conjunction'});
const termLabels: Record<GainTerm, string> = {
  long: 'Long-term', short: 'Short-term', mixed: 'Part long-term, part short-term', unknown: '',
};

/** The lines behind one total, shown in a dialog. */
interface Detail { title: string; section: TaxSection; category?: string; account?: string; included?: boolean; }

@Component({
  selector: 'daymark-taxes',
  imports: [FormSelect, Icon, Modal, PageTitle, RouterLink],
  templateUrl: './taxes.html',
  styleUrl: './taxes.css',
})
export default class Taxes {
  readonly store = inject(PreviewStore);
  readonly placeId = signal('');
  readonly detail = signal<Detail | null>(null);
  /** The dialog for the owner's answers to the estimate's questions, with its own error and saving state. */
  readonly answering = signal(false);
  readonly answerError = signal('');
  readonly answerSaving = signal(false);
  /** The year the owner picked. Without one the page shows the tax year in progress. */
  readonly picked = signal<number | null>(null);
  // The last totals stay on screen while another year loads, so the year and place controls keep their focus.
  private readonly shown = signal<TaxSummary | null>(null);
  /** The newest tax year the selected place has started. A tax year that begins in April is not open in February. */
  private readonly latest = computed(() => {
    const places = this.shown()?.places ?? [];
    return currentTaxYear((places.find(item => item.id === this.placeId()) ?? places[0])?.yearStart ?? '01-01');
  });
  readonly year = computed(() => Math.min(this.picked() ?? this.latest(), this.latest()));
  readonly summary = new WorkflowResource<TaxSummary>(this.store, () => '/taxes?year=' + this.year());
  readonly items = new WorkflowResource<TaxItems>(this.store, () => this.itemsPath());
  readonly data = computed(() => this.store.live ? this.summary.data() ?? this.shown() : sampleTaxSummary(this.year()));
  readonly place = computed(() => {
    const places = this.data()?.places ?? [];
    return places.find(item => item.id === this.placeId()) ?? places[0] ?? null;
  });
  // The first year with data stays known while another year loads, so the year list does not shrink.
  private readonly firstYear = signal(Infinity);
  readonly years = computed(() => {
    const first = Math.min(this.firstYear(), this.year());
    return Array.from({length: this.latest() - first + 1}, (_, index) => this.latest() - index);
  });
  private readonly placeKey = computed(() => this.place()?.id ?? '');
  readonly labels = incomeLabels;
  readonly country = countryName;
  readonly period = periodLabel;
  readonly yearLabel = taxYearLabel;
  readonly money = money;
  readonly date = dateLabel;

  constructor() {
    effect(() => {
      this.year();
      if (this.store.activeId() && this.store.isOwner()) untracked(() => void this.summary.load());
    });
    effect(() => {
      this.store.activeId();
      untracked(() => {
        this.detail.set(null); this.answering.set(false); this.picked.set(null); this.shown.set(null);
        this.firstYear.set(Infinity);
      });
    });
    effect(() => {
      const loaded = this.summary.data();
      if (loaded) untracked(() => this.shown.set(loaded));
    });
    effect(() => {
      const first = this.data()?.firstYear;
      if (first) untracked(() => this.firstYear.update(known => Math.min(known, first)));
    });
    effect(() => {
      if (this.detail() && this.placeKey()) untracked(() => void this.items.load());
    });
  }

  open(detail: Detail): void {
    this.items.error.set('');
    this.items.status.set('');
    this.detail.set(detail);
  }

  exportLink(place: PlaceSummary): string {
    return '/api/profiles/' + encodeURIComponent(this.store.activeId()) + '/taxes/' + encodeURIComponent(place.id) +
      '/export.csv?year=' + this.year();
  }

  plural(count: number, one: string, many: string): string {
    return count + ' ' + (count === 1 ? one : many);
  }

  hasChecks(place: PlaceSummary): boolean {
    const gaps = place.gaps;
    return !!(gaps.uncategorized.count || gaps.unassignedAccounts.length || gaps.missingRates || gaps.unreportedSales || gaps.tradesThrough.length);
  }

  /** The estimate's headline: the lowest way when the owner can choose, both ends when Daymark cannot tell. */
  estimateTotal(estimate: TaxEstimate, code: string): string {
    const totals = estimate.scenarios.map(item => item.total);
    const low = Math.min(...totals);
    const high = Math.max(...totals);
    return estimate.compare === 'range' && low !== high ? money(low, false, code) + ' – ' + money(high, false, code)
      : money(low, false, code);
  }

  /** The ways to show. When both ends of a range come to the same tax, one is enough. */
  ways(estimate: TaxEstimate): EstimateScenario[] {
    const same = estimate.compare === 'range' && estimate.scenarios.every(item => item.total === estimate.scenarios[0].total);
    return same ? estimate.scenarios.slice(0, 1) : estimate.scenarios;
  }

  /** When a sale's shares were bought, and how the place's holding rule counts it. */
  bought(row: TaxItem, code: string): string {
    if (!row.acquired) return 'No purchase date on record';
    const [first, last] = row.acquired;
    // A sale that is part long-term and part short-term shows each part, because they can cancel in the total.
    const parts = row.term === 'mixed' && row.longTerm != null && row.shortTerm != null
      ? money(row.longTerm, true, code) + ' long-term, ' + money(row.shortTerm, true, code) + ' short-term' : '';
    return ['Bought ' + dateLabel(first, true) + (last === first ? '' : ' to ' + dateLabel(last, true)),
      parts || termLabels[row.term ?? 'unknown'], row.matchedBy === 'fifo' ? 'first in, first out' : '',
    ].filter(Boolean).join(' · ');
  }

  covers(estimate: TaxEstimate): string {
    return wordList.format(estimate.covered.kinds.map(kind => estimateLabels[kind]));
  }

  answer(field: EstimateInput, code: string): string {
    return field.options?.find(option => option.value === field.value)?.label ?? money(+field.value, false, code);
  }

  amountText(field: EstimateInput): string {
    return field.answered ? (+field.value / 100).toFixed(2) : '';
  }

  /** How much the lowest way saves over the next one, when the owner has a choice to make. */
  saving(estimate: TaxEstimate): {best: EstimateScenario; next: EstimateScenario; amount: number} | null {
    if (estimate.compare !== 'choice' || estimate.scenarios.length < 2) return null;
    const [best, next] = [...estimate.scenarios].sort((a, b) => a.total - b.total);
    return {best, next, amount: next.total - best.total};
  }

  /** An amount the estimate depends on that the owner has not entered yet, so it counts as zero. */
  missing(estimate: TaxEstimate): EstimateInput | undefined {
    return estimate.inputs.find(field => field.used && !field.options && !field.answered);
  }

  openAnswers(): void {
    this.answerError.set('');
    this.answering.set(true);
  }

  async saveAnswers(form: HTMLFormElement, place: PlaceSummary, estimate: TaxEstimate): Promise<void> {
    const profile = this.store.activeId();
    const entered = new FormData(form);
    this.answerError.set('');
    try {
      const answers = Object.fromEntries(estimate.inputs.map(field => {
        const text = String(entered.get(field.id) ?? '');
        const value = field.options ? text : minor(text || '0');
        if (typeof value === 'number' && value < 0) throw new Error('Enter an amount of zero or more.');
        return [field.id, value];
      }));
      this.answerSaving.set(true);
      await this.store.api.profile(profile, 'PUT',
        '/tax-places/' + encodeURIComponent(place.id) + '/estimate?year=' + this.year(), {answers});
      if (this.store.activeId() !== profile) return;
      await this.summary.load();
      this.answering.set(false);
    } catch (error) {
      this.answerError.set(errorText(error));
    } finally {
      this.answerSaving.set(false);
    }
  }

  /** Why a line is counted or left out, when something other than the place's usual reach decided it. */
  reason(row: TaxItem, place: PlaceSummary): string {
    if (row.decidedBy === 'transaction') return row.included ? 'Counted by you' : 'Left out by you';
    if (row.decidedBy === 'scope') return row.included ? '' : 'Account is not marked as held in ' + countryName(place.country);
    const subject = row.decidedBy === 'category' ? 'Category' : 'Account';
    return subject + (row.included ? ' is always counted here' : ' is never counted here');
  }

  /** `null` removes the owner's choice for this transaction, so its category and account decide again. */
  async choose(row: TaxItem, included: boolean | null): Promise<void> {
    const place = this.place();
    if (!place) return;
    const saved = await this.items.save('PUT', '/tax-places/' + encodeURIComponent(place.id) + '/rules',
      {subject: 'transaction', subject_id: row.id, included}, included === null ? 'Your choice was removed.'
        : included ? 'Counted in ' + countryName(place.country) + '.'
        : 'Left out. You can find it under income not counted in ' + countryName(place.country) + '.');
    if (saved) await this.summary.load();
  }

  private itemsPath(): string {
    const detail = this.detail();
    const query = new URLSearchParams({year: String(this.year()), section: detail?.section ?? 'income'});
    if (detail?.category) query.set('category', detail.category);
    if (detail?.account) query.set('account', detail.account);
    if (detail?.included !== undefined) query.set('included', String(detail.included));
    return '/taxes/' + encodeURIComponent(this.placeKey()) + '/items?' + query;
  }
}
