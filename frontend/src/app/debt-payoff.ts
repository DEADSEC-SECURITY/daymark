import { FormSelect } from './form-select';
import { CurrencyReadout } from './currency-readout';
import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { Icon } from './icon';
import { ManualAccount } from './manual-account';
import { PreviewStore } from './preview-store';
import { Modal } from './ui';
import { dateKey, dayLabel, errorText, minor, WorkflowResource } from './workflow-tools';

interface Liability {
  id: string; key: string; source: 'account' | 'personal'; name: string; subtitle: string;
  kind: string; currency: string; balance: number | null; aprBps: number | null;
  minimum: number | null; planned: number | null; excluded: boolean;
  manualAprBps?: number | null; manualMinimum?: number | null;
  providerAprBps?: number | null; providerMinimum?: number | null;
}

type Strategy = 'scheduled' | 'avalanche' | 'snowball';
interface ProjectedDebt { key: string; payoffOn: string | null; interest: number; paid: number; remaining: number }
interface Projection {
  strategy: Strategy; months: number | null; payoffOn: string | null; interest: number;
  paid: number; remaining: number; balances: number[]; debts: ProjectedDebt[];
}
interface Comparison {
  asOf: string; currency: string; horizon: number; startingBalance: number;
  scheduledMonthly: number; excluded: string[]; scenarios: Projection[];
}

const STEPS = {
  scheduled: {name: 'Scheduled', description: 'Your current planned or minimum payments.', color: 'var(--muted)'},
  avalanche: {name: 'Avalanche', description: 'Directs extra payments to the highest APR first.', color: 'var(--teal-dark)'},
  snowball: {name: 'Snowball', description: 'Directs extra payments to the smallest balance first.', color: '#745999'},
} as const;

@Component({
  selector: 'daymark-debt-payoff',
  imports: [FormSelect, Icon, Modal, ManualAccount],
  templateUrl: './debt-payoff.html',
  styleUrl: './debt-payoff.css',
})
export class DebtPayoff {
  private readonly store = inject(PreviewStore);
  readonly resource = new WorkflowResource<Liability[]>(this.store, () => '/debt-payoff');
  readonly currencyChoice = signal('');
  readonly currencyList = computed(() => [...new Set((this.resource.data() ?? []).map(row => row.currency))].sort());
  readonly currency = computed(() => this.currencyChoice() || (this.currencyList().includes('USD') ? 'USD' : this.currencyList()[0] ?? 'USD'));
  readonly rows = computed(() => (this.resource.data() ?? []).filter(row => row.currency === this.currency()));
  readonly totals = computed(() => ({
    owing: this.rows().reduce((sum, row) => sum + Math.max(0, row.balance ?? 0), 0),
    scheduled: this.rows().reduce((sum, row) => sum + (this.ready(row) ? this.payment(row) ?? 0 : 0), 0),
    ready: this.rows().filter(row => this.ready(row)).length,
  }));
  readonly pending = computed(() => this.rows().filter(row => this.rowState(row) === 'Needs payoff details').length);
  readonly editor = signal<Liability | null>(null);
  readonly adding = signal(false);
  readonly comparison = signal<Comparison | null>(null);
  readonly scheduled = computed(() => this.comparison()?.scenarios.find(row => row.strategy === 'scheduled'));
  readonly strategy = signal<Strategy>('avalanche');
  readonly projection = computed(() => this.comparison()?.scenarios.find(row => row.strategy === this.strategy()));
  readonly comparing = signal(false);
  readonly comparisonError = signal('');
  readonly formError = signal('');
  readonly steps = STEPS;
  readonly monthLabel = (value: string) => dayLabel(value, {month: 'short', year: 'numeric'});
  readonly editTitle = computed(() => this.editor()?.name || 'Edit payoff details');
  readonly chart = computed(() => {
    const result = this.comparison();
    if (!result) return null;
    const maxMonth = Math.max(1, ...result.scenarios.map(row => row.balances.length - 1));
    const maxBalance = Math.max(1, ...result.scenarios.flatMap(row => row.balances));
    const lines = result.scenarios.map(row => ({
      row,
      points: row.balances.map((balance, index) =>
        `${Math.round(index * 600 / maxMonth)},${Math.round(152 - 144 * balance / maxBalance)}`).join(' '),
    }));
    return {maxMonth, maxBalance, lines};
  });

  constructor() {
    effect(() => {
      const currency = this.currency();
      if (this.store.primaryCurrency()) untracked(() => void this.readout.load([{currency, date: dateKey()}]));
    });
    effect(() => {
      this.store.activeId();
      untracked(() => {
        this.comparison.set(null);
        this.currencyChoice.set('');
        this.editor.set(null);
        this.adding.set(false);
        void this.resource.load();
      });
    });
  }

  private readonly readout = inject(CurrencyReadout);

  figure(amount: number): string {
    return this.readout.label(amount, this.currency());
  }

  value(amount: number | null): string {
    return amount === null ? '' : (amount / 100).toFixed(2);
  }

  ready(row: Liability): boolean {
    return !row.excluded && (row.balance ?? 0) > 0 && row.aprBps !== null
      && (row.minimum !== null || row.planned !== null);
  }

  terms(row: Liability): string {
    const payment = this.payment(row);
    return (row.aprBps === null ? 'No APR set' : row.aprBps / 100 + '% APR') + ' · '
      + (payment === null ? 'no payment set' : this.figure(payment) + ' a month');
  }

  payment(row: Liability): number | null {
    return row.planned === null ? row.minimum : Math.max(row.planned, row.minimum ?? 0);
  }

  rowState(row: Liability): string {
    if (row.excluded) return 'Excluded';
    if (row.balance === null) return 'Balance unavailable';
    if (row.balance <= 0) return row.balance < 0 ? 'Credit balance' : 'Paid off';
    return this.ready(row) ? 'Included' : 'Needs payoff details';
  }

  savings(row: Projection): string {
    const baseline = this.scheduled();
    if (row.strategy === 'scheduled' || row.months === null || !baseline || baseline.months === null) return '';
    const months = baseline.months - row.months;
    const interest = baseline.interest - row.interest;
    const portions: string[] = [];
    if (months > 0) portions.push(`${months} ${months === 1 ? 'month' : 'months'} sooner`);
    if (interest > 0) portions.push(`${this.figure(interest)} less interest`);
    if (interest < 0) portions.push(`${this.figure(-interest)} more interest`);
    return portions.length ? portions.join(' · ') + ' vs. scheduled' : '';
  }

  resetComparison(): void {
    this.comparison.set(null);
    this.comparisonError.set('');
  }

  selectCurrency(currency: string): void {
    this.resetComparison();
    this.currencyChoice.set(currency);
  }

  edit(row: Liability): void {
    this.formError.set('');
    this.resource.error.set('');
    this.editor.set(row);
  }

  async compare(monthly: string, oneTime: string): Promise<void> {
    if (this.comparing()) return;
    this.comparisonError.set('');
    this.comparing.set(true);
    const profile = this.store.activeId();
    const currency = this.currency();
    try {
      const monthlyExtra = minor(monthly.trim() || '0');
      const oneTimeExtra = minor(oneTime.trim() || '0');
      if (monthlyExtra < 0 || oneTimeExtra < 0) throw new Error('Enter extra payments of zero or more.');
      const result = await this.store.api.profile<Comparison>(profile, 'POST', '/debt-payoff/simulation',
        {currency, monthly_extra: monthlyExtra, one_time: oneTimeExtra});
      if (profile === this.store.activeId() && currency === this.currency()) this.comparison.set(result);
    } catch (error) {
      if (profile === this.store.activeId()) this.comparisonError.set(errorText(error));
    } finally {
      this.comparing.set(false);
    }
  }

  nameFor(key: string): string {
    return this.rows().find(row => row.key === key)?.name ?? 'Debt';
  }

  async saveTerms(event: Event, form: HTMLFormElement, row: Liability): Promise<void> {
    event.preventDefault();
    this.formError.set('');
    const values = new FormData(form);
    const readValue = (key: string) => {
      const text = String(values.get(key) ?? '').trim();
      return text ? minor(text) : null;
    };
    try {
      const apr = row.source === 'personal' ? row.aprBps : readValue('apr');
      const minimum = readValue('minimum');
      const planned = readValue('planned');
      if ((apr ?? 0) < 0 || (apr ?? 0) > 100_000) throw new Error('Enter an APR between 0% and 1,000%.');
      if ((minimum ?? 0) < 0 || (planned ?? 0) < 0) throw new Error('Enter payments of zero or more.');
      if (planned !== null && planned < (minimum ?? 0)) throw new Error('Planned payment must cover the minimum payment.');
      if (await this.resource.save('PUT', '/debt-payoff/' + row.key,
        {apr_bps: apr, minimum, planned, excluded: values.has('excluded')}, 'Payoff details saved.')) {
        this.editor.set(null);
        this.resetComparison();
      }
    } catch (error) { this.formError.set(errorText(error)); }
  }

  async accountCreated(id: string): Promise<void> {
    this.adding.set(false);
    await this.resource.load();
    const account = this.resource.data()?.find(row => row.source === 'account' && row.id === id);
    if (account) {
      this.selectCurrency(account.currency);
      this.edit(account);
    }
  }
}
