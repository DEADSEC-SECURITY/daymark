import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { categoryLabel, money, type Profile } from './finance';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { PageTitle } from './ui';

interface Flow { income: number; spending: number; net: number }
interface Budget { categoryId: string; amount: number; name: string; archived: boolean }
interface Report {
  trend: ({month: string} & Flow)[];
  accounts: ({accountId: string} & Flow)[];
  categories: ({categoryId: string | null} & Flow)[];
  budgets: Budget[];
  currencies: string[];
}

const zero = (): Flow => ({ income: 0, spending: 0, net: 0 });

function currentMonth(): string {
  const today = new Date();
  return today.getFullYear() + '-' + String(today.getMonth() + 1).padStart(2, '0');
}

@Component({
  selector: 'daymark-planning',
  imports: [Icon, PageTitle, RouterLink],
  templateUrl: './planning.html',
})
export default class Planning {
  private readonly route = inject(ActivatedRoute);
  readonly store = inject(PreviewStore);
  readonly mode = this.route.snapshot.data['mode'] as 'cash-flow' | 'budget' | 'reports';
  readonly titles = { 'cash-flow': 'Cash flow', budget: 'Budget', reports: 'Reports' };
  readonly month = signal(this.store.live ? currentMonth() : '2026-12');
  readonly currency = signal(this.store.profile().accounts.find(account => account.currency)?.currency ?? 'USD');
  readonly answer = signal<{ key: string; report: Report } | null>(null);
  readonly loading = signal(false);
  readonly error = signal('');
  readonly status = signal('');
  readonly saving = signal(false);
  readonly editor = signal<{ categoryId: string; value: string } | null>(null);
  private readonly currenciesSeen = signal<{profile: string; entries: string[]} | null>(null);
  private readonly sampleBudgets = signal<Record<string, Budget[]>>({});
  private request = 0;
  readonly key = computed(() => [this.store.activeId(), this.month(), this.currency()].join('/'));
  readonly report = computed(() => {
    const result = this.answer();
    return result?.key === this.key() ? result.report : null;
  });
  readonly currencies = computed(() => [...new Set([
    this.currency(), ...(this.currenciesSeen()?.profile === this.store.activeId() ? this.currenciesSeen()?.entries ?? [] : []),
    ...this.store.profile().accounts.flatMap(account => account.currency ?? []),
  ])].sort());
  readonly selectedFlow = computed(() => this.report()?.trend.at(-1) ?? zero());
  private readonly tableCurrency = computed(() => /^[A-Z]{3}$/.test(this.currency())
    ? new Intl.NumberFormat('en-US', {style: 'currency', currency: this.currency(), currencyDisplay: 'narrowSymbol'})
    : null);
  readonly chartRange = computed(() => {
    const points = (this.report()?.trend ?? []).flatMap(entry => [entry.income, entry.spending]);
    const bottom = -Math.min(0, ...points);
    const total = Math.max(1, Math.max(0, ...points) + bottom);
    return { total, zero: 100 * bottom / total };
  });
  readonly budgetRows = computed(() => {
    const report = this.report();
    if (!report) return [];
    const budgets = new Map(report.budgets.map(budget => [budget.categoryId, budget]));
    const actuals = new Map(report.categories.map(row => [row.categoryId, row.spending]));
    const choices = this.store.categoryChoices().filter(entry => entry.kind === 'expense').map(category => ({
      id: category.id, name: this.categoryName(category.id), target: budgets.get(category.id)?.amount ?? 0,
      spending: actuals.get(category.id) ?? 0, archived: false,
    }));
    const archived = report.budgets.filter(entry => entry.archived).map(entry => ({
      id: entry.categoryId, name: entry.name + ' (archived)', target: entry.amount,
      spending: actuals.get(entry.categoryId) ?? 0, archived: true,
    }));
    return [...choices, ...archived];
  });
  readonly planned = computed(() => this.budgetRows().reduce((sum, row) => sum + row.target, 0));
  readonly spentInBudget = computed(() => this.budgetRows().reduce((sum, row) => sum + (row.target ? row.spending : 0), 0));
  readonly categoryRows = computed(() => [...(this.report()?.categories ?? [])]
    .sort((a, b) => b.spending - a.spending || b.income - a.income));
  readonly accountRows = computed(() => [...(this.report()?.accounts ?? [])]
    .sort((a, b) => this.accountName(a.accountId).localeCompare(this.accountName(b.accountId))));

  constructor() {
    effect(() => {
      this.key();
      this.editor.set(null);
      this.status.set('');
      untracked(() => void this.load());
    });
  }

  money(amount: number): string { return money(amount, false, this.currency()); }
  tableMoney(amount: number): string {
    const formatter = this.tableCurrency();
    return formatter ? (amount < 0 ? '−' : '') + formatter.format(Math.abs(amount) / 100) : this.money(amount);
  }
  barHeight(amount: number): number { return 100 * Math.abs(amount) / this.chartRange().total; }
  categoryName(id: string): string { return categoryLabel(this.store.profile().categories, id); }
  accountName(id: string): string { return this.store.profile().accounts.find(account => account.id === id)?.name ?? 'Account'; }
  monthLabel(month: string, style: 'long' | 'short' | 'compact' = 'long'): string {
    return new Intl.DateTimeFormat('en-US', {
      month: style === 'long' ? 'long' : 'short',
      ...(style === 'short' ? {} : {year: style === 'compact' ? '2-digit' : 'numeric'}), timeZone: 'UTC',
    }).format(new Date(month + '-01T00:00:00Z'));
  }

  changeMonth(value: string): void { if (/^[0-9]{4}-(0[1-9]|1[0-2])$/.test(value)) this.month.set(value); }

  async load(): Promise<void> {
    const profileId = this.store.activeId();
    if (!profileId) return;
    const key = this.key();
    const month = this.month();
    const currency = this.currency();
    const request = ++this.request;
    this.error.set('');
    this.loading.set(true);
    try {
      const query = new URLSearchParams({month, currency});
      const report = this.store.live
        ? await this.store.api.profile<Report>(profileId, 'GET', '/monthly-report?' + query)
        : sampleReport(this.store.profile(), month, currency, this.sampleBudgets()[key] ?? []);
      if (request === this.request && key === this.key()) {
        this.answer.set({ key, report });
        this.currenciesSeen.set({profile: profileId, entries: report.currencies});
      }
    } catch (error) {
      if (request === this.request && key === this.key()) this.error.set(error instanceof Error ? error.message : 'Unable to load this month.');
    } finally {
      if (request === this.request && key === this.key()) this.loading.set(false);
    }
  }

  edit(categoryId: string, amount: number): void {
    this.status.set('');
    this.editor.set({categoryId, value: amount ? (amount / 100).toFixed(2) : ''});
  }

  async saveBudget(id: string, value: string): Promise<void> {
    if (this.saving()) return;
    const match = /^([0-9]{1,8})(?:\.([0-9]{1,2}))?$/.exec(value.trim());
    if (!match) {
      this.status.set('Enter an amount with up to two decimal places.');
      return;
    }
    const amount = Number(match[1]) * 100 + Number((match[2] ?? '').padEnd(2, '0'));
    const key = this.key();
    this.saving.set(true);
    this.status.set('');
    try {
      if (this.store.live) {
        await this.store.api.profile(this.store.activeId(), 'PUT', '/budgets/' + encodeURIComponent(id),
          {month: this.month(), currency: this.currency(), amount});
      } else {
        const budget = {categoryId: id, amount, name: this.categoryName(id), archived: false};
        this.sampleBudgets.update(all => ({...all, [key]: [
          ...(all[key] ?? []).filter(row => row.categoryId !== id), ...(amount ? [budget] : []),
        ]}));
      }
      if (key !== this.key()) return;
      this.editor.set(null);
      this.status.set(amount ? 'Budget saved.' : 'Budget removed.');
      await this.load();
    } catch (error) {
      if (key === this.key()) this.status.set(error instanceof Error ? error.message : 'Unable to save this budget.');
    } finally {
      this.saving.set(false);
    }
  }
}

function sampleReport(profile: Profile, month: string, currency: string, budgets: Budget[]): Report {
  const byCategory = new Map<string | null, Flow>();
  const byAccount = new Map<string, Flow>();
  const [year, number] = month.split('-').map(Number);
  const trend = Array.from({length: 6}, (_, index) => ({
    month: new Date(Date.UTC(year, number - 6 + index, 1)).toISOString().slice(0, 7), ...zero(),
  }));
  for (const row of profile.transactions) {
    const category = profile.categories.find(entry => entry.id === row.categoryId);
    const period = trend.find(entry => row.date.startsWith(entry.month));
    if (!period || row.pending || (row.currency ?? 'USD') !== currency ||
      (category ? category.kind === 'transfer' : row.transfer)) continue;
    const income = category ? category.kind === 'income' : row.amount > 0;
    if (period.month === month) {
      const categoryFlow = byCategory.get(row.categoryId) ?? zero();
      const accountFlow = byAccount.get(row.accountId) ?? zero();
      byCategory.set(row.categoryId, categoryFlow);
      byAccount.set(row.accountId, accountFlow);
      for (const flow of [categoryFlow, accountFlow]) {
        if (income) flow.income += row.amount;
        else flow.spending -= row.amount;
        flow.net += row.amount;
      }
    }
    if (income) period.income += row.amount;
    else period.spending -= row.amount;
    period.net += row.amount;
  }
  return { trend, accounts: [...byAccount].map(([accountId, flow]) => ({accountId, ...flow})),
    categories: [...byCategory].map(([categoryId, flow]) => ({categoryId, ...flow})), budgets, currencies: [currency] };
}
