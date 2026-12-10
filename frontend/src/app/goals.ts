import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { type Account, money } from './finance';
import { Icon } from './icon';
import { CurrencyReadout } from './currency-readout';
import { PreviewStore } from './preview-store';
import { Modal, PageTitle } from './ui';
import { dateKey, dayLabel, errorText, minor, WorkflowResource } from './workflow-tools';

type FundingMode = 'none' | 'balance' | 'allocation';
interface Funding { id: string; name: string; institution: string | null; mode: Exclude<FundingMode, 'none'>;
  amount: number; balance: number | null }
interface Goal { id: string; name: string; currency: string; target: number; deadline: string | null;
  allocations: Record<string, number>; linkedAccounts: string[]; funding: Funding[]; fundingGap: boolean; saved: number }
interface HistoryMonth { month: string; amount: number | null; complete: boolean }
interface Forecast {
  status: 'funded' | 'insufficient' | 'flat' | 'far' | 'estimated' | 'funding-gap';
  monthlyRate: number | null; monthsObserved: number; monthsRemaining: number | null; expectedOn: string | null;
}
interface GoalDetail extends Goal { asOf: string; source: 'recorded' | 'accounts' | null; history: HistoryMonth[]; forecast: Forecast }
interface FundingDraft { mode: FundingMode; amount: string }

@Component({
  selector: 'daymark-goals',
  imports: [Icon, Modal, PageTitle, RouterLink],
  templateUrl: './goals.html',
  styleUrl: './goals.css',
})
export default class Goals {
  readonly store = inject(PreviewStore);
  private readonly router = inject(Router);
  private readonly route = inject(ActivatedRoute);
  private readonly params = toSignal(this.route.paramMap, { initialValue: this.route.snapshot.paramMap });
  readonly id = computed(() => this.params().get('goalId') ?? '');
  readonly resource = new WorkflowResource<Goal[]>(this.store, () => '/goals', this.store.canEdit);
  readonly details = new WorkflowResource<GoalDetail>(this.store, () => '/goals/' + encodeURIComponent(this.id()));
  readonly editor = signal<Goal | null>(null);
  readonly editorError = signal('');
  readonly currency = signal('USD');
  readonly draft = signal<Record<string, FundingDraft>>({});
  readonly confirmRemove = signal(false);
  readonly money = money;
  readonly date = (value: string) => dayLabel(value, {month: 'short', day: 'numeric', year: 'numeric'});
  readonly month = (value: string) => dayLabel(value, {month: 'short', year: 'numeric'});
  readonly shortMonth = (value: string) => dayLabel(value, {month: 'short'});
  private readonly assets = computed(() => this.store.profile().accounts.filter(account => !['credit', 'loan', 'car'].includes(account.kind)));
  readonly currencies = computed(() => [...new Set([this.currency(), ...this.assets()
    .map(account => account.currency ?? 'USD').filter(code => /^[A-Z]{3}$/.test(code))])].sort());
  readonly accountChoices = computed(() => {
    const goal = this.editor();
    const otherGoals = (this.resource.data() ?? []).filter(row => row.id !== goal?.id);
    return this.assets().filter(account => account.currency === this.currency()).map(account => {
      const dedicated = otherGoals.find(row => row.linkedAccounts.includes(account.id));
      const reserved = otherGoals.reduce((sum, row) => sum + (row.allocations[account.id] ?? 0), 0);
      return {account, dedicated, reserved, available: Math.max(0, (account.balance ?? 0) - reserved)};
    });
  });
  readonly unavailable = computed(() => {
    const goal = this.editor();
    if (goal?.currency !== this.currency()) return [];
    const ids = new Set(this.accountChoices().map(row => row.account.id));
    return goal.funding.filter(row => !ids.has(row.id));
  });
  readonly selectedCount = computed(() => [
    ...this.accountChoices().map(row => row.account.id), ...this.unavailable().map(row => row.id),
  ].filter(id => this.draft()[id]?.mode && this.draft()[id].mode !== 'none').length);
  readonly chart = computed(() => {
    const detail = this.details.data();
    if (!detail) return null;
    const target = this.store.primaryCurrency();
    const converted = target ? detail.history.map(row => ({
      ...row, amount: row.amount === null ? null : this.readout.amount(row.amount, detail.currency, this.historyRateDay(row, detail.asOf)),
    })) : null;
    const usingPrimary = converted?.every((row, index) => row.amount !== null || detail.history[index].amount === null);
    const rows = usingPrimary ? converted! : detail.history;
    const currency = usingPrimary ? target! : detail.currency;
    const values = rows.map(row => row.amount).filter((amount): amount is number => amount !== null);
    if (!values.length) return null;
    const top = Math.max(...values, 0);
    const bottom = Math.min(...values, 0);
    const span = Math.max(top - bottom, 1);
    const zero = -100 * bottom / span;
    return {top, bottom, zero, currency, rows: rows.map(row => ({
      ...row, bottom: (Math.min(0, row.amount ?? 0) - bottom) * 100 / span,
      height: Math.abs(row.amount ?? 0) * 100 / span,
    }))};
  });

  readonly readout = inject(CurrencyReadout);
  readonly summary = computed(() => {
    const goals = this.resource.data() ?? [];
    const currency = goals[0]?.currency;
    if (goals.length < 2 || goals.some(goal => goal.currency !== currency)) return null;
    const open = goals.filter(goal => goal.saved < goal.target);
    return {currency, saved: goals.reduce((sum, goal) => sum + goal.saved, 0),
      target: goals.reduce((sum, goal) => sum + goal.target, 0),
      remaining: open.reduce((sum, goal) => sum + goal.target - goal.saved, 0), open: open.length,
      gaps: goals.filter(goal => goal.fundingGap).map(goal => goal.name)};
  });

  constructor() {
    effect(() => {
      const details = this.details.data();
      const list = this.resource.data() ?? [];
      if (!this.store.primaryCurrency()) return;
      const days = list.map(goal => ({currency: goal.currency, date: dateKey()}));
      if (details) {
        days.push({currency: details.currency, date: details.asOf});
        days.push(...details.history.map(row => ({currency: details.currency, date: this.historyRateDay(row, details.asOf)})));
      }
      untracked(() => void this.readout.load(days));
    });
    effect(() => {
      this.store.activeId();
      const id = this.id();
      untracked(() => {
        this.editor.set(null);
        this.resource.status.set('');
        void this.resource.load();
        if (id) void this.details.load();
      });
    });
  }

  private historyRateDay(row: HistoryMonth, asOf: string): string {
    if (!row.complete) return asOf;
    const [year, month] = row.month.split('-').map(Number);
    return new Date(Date.UTC(year, month, 0)).toISOString().slice(0, 10);
  }

  percent(goal: Goal): number {
    return goal.target ? Math.min(100, Math.floor(goal.saved * 100 / goal.target)) : 0;
  }

  remaining(goal: Goal): number {
    return Math.max(0, goal.target - goal.saved);
  }

  forecastLabel(forecast: Forecast): string {
    if (forecast.expectedOn) return this.month(forecast.expectedOn);
    switch (forecast.status) {
      case 'funded': return 'Goal reached';
      case 'flat': return 'No positive pace';
      case 'far': return 'Beyond 50 years';
      case 'funding-gap': return 'Check funding accounts';
      default: return 'More history needed';
    }
  }

  pace(goal: GoalDetail): {late: boolean; text: string} | null {
    const expected = goal.forecast.expectedOn;
    if (!expected || !goal.deadline) return null;
    const count = (value: string) => +value.slice(0, 4) * 12 + +value.slice(5, 7);
    const months = count(expected) - count(goal.deadline);
    if (!months) return {late: false, text: 'In line with your target date'};
    const span = Math.abs(months) + (Math.abs(months) === 1 ? ' month' : ' months');
    return {late: months > 0, text: span + (months > 0 ? ' after' : ' ahead of') + ' your target date'};
  }

  editorContext(goal: Goal): string {
    return goal.id ? goal.name + ' · ' + money(goal.saved, false, goal.currency) + ' of ' + money(goal.target, false, goal.currency) + ' saved' : '';
  }

  historyCaption(goal: GoalDetail): string {
    if (goal.source === 'recorded') return 'Actual contributions recorded in Budget.';
    if (goal.source === 'accounts') return 'Posted deposits minus withdrawals in accounts linked by full balance.';
    return 'Link an account balance or record contributions in Budget to see your history.';
  }

  compactAmount(amount: number, currency: string): string {
    return new Intl.NumberFormat('en-US', { style: 'currency', currency, notation: 'compact',
      currencyDisplay: 'narrowSymbol', maximumFractionDigits: 1 }).format(amount / 100);
  }

  open(goal?: Goal): void {
    const preferred = this.assets().find(account => account.kind === 'savings' && /^[A-Z]{3}$/.test(account.currency ?? ''));
    this.currency.set(goal?.currency ?? preferred?.currency ?? 'USD');
    this.editorError.set('');
    this.resource.error.set('');
    this.confirmRemove.set(false);
    this.draft.set(Object.fromEntries((goal?.funding ?? []).map(row => [
      row.id, {mode: row.mode, amount: row.mode === 'allocation' ? (row.amount / 100).toFixed(2) : ''},
    ])));
    this.editor.set(goal ?? {id: '', name: '', currency: this.currency(), target: 0, deadline: null,
      allocations: {}, linkedAccounts: [], funding: [], fundingGap: false, saved: 0});
  }

  setMode(id: string, mode: FundingMode): void {
    this.draft.update(rows => ({...rows, [id]: {mode, amount: rows[id]?.amount ?? ''}}));
  }

  toggleAccount(id: string, enabled: boolean, hasReservedBalance: boolean): void {
    const fixed = hasReservedBalance || !!this.draft()[id]?.amount.trim();
    this.setMode(id, enabled ? (fixed ? 'allocation' : 'balance') : 'none');
  }

  setAmount(id: string, amount: string): void {
    this.draft.update(rows => ({...rows, [id]: {mode: 'allocation', amount}}));
  }

  async save(event: Event, form: HTMLFormElement, goal: Goal): Promise<void> {
    event.preventDefault();
    this.editorError.set('');
    const data = new FormData(form);
    try {
      const target = minor(String(data.get('target')));
      if (target <= 0) throw new Error('Enter a target greater than zero.');
      const allocations: Record<string, number> = {};
      const linkedAccounts: string[] = [];
      const choices = [...this.accountChoices().map(row => row.account.id), ...this.unavailable().map(row => row.id)];
      for (const id of choices) {
        const row = this.draft()[id];
        if (row?.mode === 'balance') linkedAccounts.push(id);
        if (row?.mode === 'allocation') {
          const amount = minor(row.amount);
          if (amount <= 0) throw new Error('Enter a fixed amount greater than zero, or unlink the account.');
          allocations[id] = amount;
        }
      }
      const ok = await this.resource.save(goal.id ? 'PUT' : 'POST', '/goals' + (goal.id ? '/' + goal.id : ''),
        {name: data.get('name'), target, deadline: data.get('deadline') || null, currency: this.currency(),
          allocations, linked_accounts: linkedAccounts}, 'Goal saved.');
      if (ok) {
        this.editor.set(null);
        if (this.id()) await this.details.load();
      }
    } catch (error) { this.editorError.set(errorText(error)); }
  }

  async remove(goal: Goal): Promise<void> {
    if (await this.resource.save('DELETE', '/goals/' + goal.id, undefined, 'Goal removed.')) {
      this.editor.set(null);
      if (this.id()) await this.router.navigate(['/goals']);
    }
  }
}
