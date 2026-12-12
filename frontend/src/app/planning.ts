import { FormSelect } from './form-select';
import { FormSwitch } from './form-switch';
import { CurrencyReadout } from './currency-readout';
import { NgTemplateOutlet } from '@angular/common';
import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';
import { CategorySymbol } from './category-symbol';
import { categoryLabel, currencyDigits, money, type Profile } from './finance';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { Modal, PageTitle } from './ui';
import { errorText, minor } from './workflow-tools';

interface Flow { income: number; spending: number; net: number }
type BudgetKind = 'income' | 'expense';
interface Budget { categoryId: string; amount: number; name: string; kind: BudgetKind; archived: boolean }
interface Rollover { start: string; target: number; interval: number; enabled: boolean; carried: number; reserve: number }
interface Flex { amount: number; categories: string[]; spent: number; allocated: number; unallocated: number }
interface Contribution {
  goalId: string; name: string; planned: number; contributed: number;
  override: number | null; scheduled: number | null; repeats: boolean;
}
interface Report {
  trend: ({month: string} & Flow)[];
  accounts: ({accountId: string} & Flow)[];
  categories: ({categoryId: string | null} & Flow)[];
  budgets: Budget[];
  currencies: string[];
  rollovers?: Record<string, Rollover>;
  flex?: Flex | null;
  contributions?: Contribution[];
}

const zero = (): Flow => ({ income: 0, spending: 0, net: 0 });

function currentMonth(): string {
  const today = new Date();
  return today.getFullYear() + '-' + String(today.getMonth() + 1).padStart(2, '0');
}

@Component({
  selector: 'daymark-planning',
  imports: [FormSelect, FormSwitch, CategorySymbol, Icon, Modal, NgTemplateOutlet, PageTitle, RouterLink],
  templateUrl: './planning.html',
  styleUrl: './planning.css',
})
export default class Planning {
  readonly store = inject(PreviewStore);
  readonly month = signal(this.store.live ? currentMonth() : '2026-12');
  readonly currency = signal(this.store.profile().accounts.find(account => account.currency)?.currency ?? 'USD');
  readonly answer = signal<{ key: string; report: Report } | null>(null);
  readonly loading = signal(false);
  readonly error = signal('');
  readonly status = signal('');
  readonly saving = signal(false);
  readonly editor = signal<{ categoryId: string; value: string; kind: BudgetKind } | null>(null);
  readonly rolloverEditor = signal<{id: string; config: Rollover} | null>(null);
  readonly flexEditor = signal<Flex | null>(null);
  readonly contributionEditor = signal<Contribution | null>(null);
  readonly flexSelection = signal<ReadonlySet<string>>(new Set());
  readonly flexFilter = signal('');
  readonly rolloverEnabled = signal(false);
  readonly contributionRepeats = signal(false);
  readonly showAllExpenses = signal(false);
  readonly showAllIncome = signal(false);
  readonly expenseCategories = computed(() => this.store.categoryChoices().filter(entry => entry.kind === 'expense'));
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
  private readonly tableCurrency = computed(() => /^[A-Z]{3}$/.test(this.currency())
    ? new Intl.NumberFormat('en-US', {style: 'currency', currency: this.currency(), currencyDisplay: 'narrowSymbol', ...currencyDigits})
    : null);
  private readonly categoryActuals = computed(() => new Map((this.report()?.categories ?? []).map(row => [row.categoryId, row])));
  readonly incomeRows = computed(() => this.rowsFor('income'));
  readonly budgetRows = computed(() => this.rowsFor('expense'));
  readonly otherRows = computed(() => this.budgetRows().filter(row => !row.flexible));
  readonly flexibleRows = computed(() => this.budgetRows().filter(row => row.flexible));
  readonly abs = Math.abs;
  readonly plannedIncome = computed(() => this.incomeRows().reduce((sum, row) => sum + row.target, 0));
  readonly received = computed(() => this.report()?.trend.at(-1)?.income ?? 0);
  readonly contributions = computed(() => this.report()?.contributions ?? []);
  readonly plannedSavings = computed(() => this.contributions().reduce((sum, row) => sum + row.planned, 0));
  readonly contributed = computed(() => this.contributions().reduce((sum, row) => sum + row.contributed, 0));
  readonly planned = computed(() => (this.report()?.flex?.amount ?? 0) +
    this.budgetRows().reduce((sum, row) => sum + (row.flexible ? 0 : row.target), 0));
  readonly leftToBudget = computed(() => this.plannedIncome() - this.planned() - this.plannedSavings());
  readonly carried = computed(() => this.budgetRows().reduce((sum, row) => sum + (row.flexible ? 0 : row.carried), 0));
  readonly spentInBudget = computed(() => (this.report()?.flex?.spent ?? 0) +
    this.budgetRows().reduce((sum, row) => sum + (!row.flexible && (row.target || row.rollover) ? row.actual : 0), 0));

  readonly expenseView = computed(() => this.grouped(this.otherRows(), false, this.showAllExpenses()));
  readonly flexView = computed(() => this.grouped(this.flexibleRows(), true, true));
  /** Income rows that have a target or income this month; the rest wait behind a toggle. */
  readonly incomeView = computed(() => {
    const editing = this.editor()?.categoryId;
    const rows = this.incomeRows().map(row => ({...row, label: row.category?.name ?? row.name,
      percent: row.custom ? this.percent(row.actual, row.target) : 0,
      detail: row.custom ? this.tableMoney(row.actual) + ' of ' + this.tableMoney(row.target) : this.tableMoney(row.actual) + ' received'}));
    const shown = rows.filter(row => this.showAllIncome() || row.custom || row.actual || row.id === editing);
    return {rows: shown, hidden: rows.length - shown.length};
  });
  readonly flexChoices = computed(() => {
    const filter = this.flexFilter().trim().toLowerCase();
    const groups = new Map<string, {id: string; name: string; item: ReturnType<Planning['expenseCategories']>[number]}[]>();
    for (const item of this.expenseCategories()) {
      if (filter && !this.categoryName(item.id).toLowerCase().includes(filter)) continue;
      const name = this.groupName(item.parentId);
      groups.set(name, [...(groups.get(name) ?? []), {id: item.id, name: item.name, item}]);
    }
    return [...groups].map(([name, items]) => ({name, items: items.map(entry => entry.item)}));
  });

  percent(amount: number, limit: number): number {
    return limit > 0 ? Math.min(100, Math.max(0, amount / limit * 100)) : 0;
  }

  private groupName(parentId: string | null | undefined): string {
    return this.store.profile().categories.find(category => category.id === parentId)?.name ?? 'Other categories';
  }

  /**
   * Groups expense rows under their parent category and prepares each row's progress and wording.
   * Rows with no budget, rollover or spending are left out unless everything is requested.
   */
  private grouped(source: ReturnType<Planning['rowsFor']>, flexible: boolean, everything: boolean) {
    const editing = this.editor()?.categoryId;
    const rows = source.map(row => {
      const limit = row.target + (flexible ? 0 : row.carried);
      const tracked = !!row.target || (!flexible && !!row.rollover);
      const left = limit - row.actual;
      return {...row, label: row.category?.name ?? row.name, limit, tracked,
        percent: tracked ? this.percent(row.actual, limit) : 0,
        state: !tracked || limit <= 0 ? '' : row.actual > limit ? 'over' : row.actual >= limit * .75 ? 'warn' : '',
        headline: tracked ? this.tableMoney(Math.abs(left)) + (left < 0 ? ' over' : ' left') : this.tableMoney(row.actual) + ' spent',
        detail: tracked ? this.tableMoney(row.actual) + ' of ' + this.tableMoney(limit) +
          (!flexible && row.rollover && row.carried ? ' · ' + this.tableMoney(row.carried) + ' carried' : '') : 'No ' + (flexible ? 'limit' : 'budget')};
    });
    const shown = rows.filter(row => everything || row.tracked || row.actual || row.custom || row.id === editing);
    const groups = new Map<string, typeof shown>();
    for (const row of shown) {
      const name = row.archived ? 'Archived' : this.groupName(row.category?.parentId);
      groups.set(name, [...(groups.get(name) ?? []), row]);
    }
    return {hidden: rows.length - shown.length, groups: [...groups].map(([name, items]) => ({name, rows: items,
      spent: items.reduce((sum, row) => sum + row.actual, 0), limit: items.reduce((sum, row) => sum + (row.tracked ? row.limit : 0), 0)}))};
  }

  private rowsFor(kind: BudgetKind) {
    const report = this.report();
    if (!report) return [];
    const budgets = new Map(report.budgets.map(budget => [budget.categoryId, budget]));
    const actuals = this.categoryActuals();
    const metric = kind === 'expense' ? 'spending' : 'income';
    const flex = new Set(report.flex?.categories ?? []);
    const choices = this.store.categoryChoices().filter(category => category.kind === kind).map(category => {
      const rollover = report.rollovers?.[category.id];
      const explicit = budgets.get(category.id);
      const flexible = flex.has(category.id);
      return {id: category.id, category, name: this.categoryName(category.id),
        target: explicit?.amount ?? (flexible ? 0 : rollover?.reserve ?? 0),
        actual: actuals.get(category.id)?.[metric] ?? 0, archived: false, custom: !!explicit,
        carried: rollover?.carried ?? 0, rollover: rollover ?? null, flexible};
    });
    const archived = report.budgets.filter(entry => entry.archived && (entry.kind === 'income') === (kind === 'income')).map(entry => ({
      id: entry.categoryId, category: null, name: entry.name + ' (archived)', target: entry.amount,
      actual: actuals.get(entry.categoryId)?.[metric] ?? 0, archived: true, custom: true, carried: 0, rollover: null, flexible: false,
    }));
    return [...choices, ...archived];
  }

  readonly readout = inject(CurrencyReadout);
  readonly rateDate = computed(() => this.month() + '-01');

  constructor() {
    effect(() => {
      const currency = this.currency();
      const date = this.rateDate();
      if (this.store.primaryCurrency()) untracked(() => void this.readout.load([{currency, date}]));
    });
    effect(() => {
      this.key();
      this.store.budgetRevision();
      this.editor.set(null);
      this.rolloverEditor.set(null);
      this.flexEditor.set(null);
      this.contributionEditor.set(null);
      this.showAllExpenses.set(false);
      this.showAllIncome.set(false);
      this.status.set('');
      untracked(() => void this.load());
    });
  }

  money(amount: number): string { return this.readout.label(amount, this.currency(), this.rateDate()); }
  tableMoney(amount: number): string {
    if (this.store.primaryCurrency()) return this.money(amount);
    const formatter = this.tableCurrency();
    return formatter ? (amount < 0 ? '−' : '') + formatter.format(Math.abs(amount) / 100) : this.money(amount);
  }
  categoryName(id: string): string { return categoryLabel(this.store.profile().categories, id); }
  accountName(id: string): string { return this.store.profile().accounts.find(account => account.id === id)?.name ?? 'Account'; }
  monthLabel(month: string): string {
    return new Intl.DateTimeFormat('en-US', {month: 'long', year: 'numeric', timeZone: 'UTC'})
      .format(new Date(month + '-01T00:00:00Z'));
  }

  changeMonth(value: string): void { if (/^[0-9]{4}-(0[1-9]|1[0-2])$/.test(value)) this.month.set(value); }
  shiftMonth(step: number): void {
    const [year, month] = this.month().split('-').map(Number);
    const next = new Date(Date.UTC(year, month - 1 + step, 1));
    this.changeMonth(String(next.getUTCFullYear()).padStart(4, '0') + '-' + String(next.getUTCMonth() + 1).padStart(2, '0'));
  }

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

  openRollover(id: string, current: Rollover | null): void {
    this.status.set('');
    this.rolloverEnabled.set(current?.enabled ?? false);
    this.rolloverEditor.set({id, config: current ?? {
      start: this.month() + '-01', target: 0, interval: 12, enabled: false, carried: 0, reserve: 0,
    }});
  }

  openFlex(): void {
    this.status.set('');
    const flex = this.report()?.flex ?? {amount: 0, categories: [], spent: 0, allocated: 0, unallocated: 0};
    this.flexSelection.set(new Set(flex.categories));
    this.flexFilter.set('');
    this.flexEditor.set(flex);
  }

  selectFlex(id: string, checked: boolean): void {
    this.flexSelection.update(old => {
      const next = new Set(old);
      if (checked) next.add(id);
      else next.delete(id);
      return next;
    });
  }

  async saveRollover(id: string, month: string, target: string, interval: number, enabled: boolean): Promise<void> {
    try {
      const cents = target.trim() ? minor(target) : 0;
      if (cents < 0 || !month) throw new Error('Choose a starting month and a nonnegative expense amount.');
      if (await this.saveSetting('/budget-settings/' + id + '/rollover', {currency: this.currency(),
        start: month + '-01', target: cents, interval, enabled}, enabled ? 'Rollover saved.' : 'Rollover disabled.')) this.rolloverEditor.set(null);
    } catch (error) { this.status.set(errorText(error)); }
  }

  async saveFlex(value: string): Promise<void> {
    try {
      const amount = minor(value);
      if (amount < 0) throw new Error('Enter a nonnegative flexible spending limit.');
      if (await this.saveSetting('/budget-settings/flex', {currency: this.currency(), month: this.month() + '-01',
        amount, categories: [...this.flexSelection()]}, amount ? 'Flexible budget saved.' : 'Flexible budget removed.')) this.flexEditor.set(null);
    } catch (error) { this.status.set(errorText(error)); }
  }

  openContribution(row: Contribution): void {
    this.status.set('');
    this.contributionRepeats.set(row.repeats);
    this.contributionEditor.set(row);
  }

  async saveContribution(row: Contribution, target: string, actual: string, repeats: boolean): Promise<void> {
    try {
      let planned = target.trim() ? minor(target) : null;
      const contributed = actual.trim() ? minor(actual) : 0;
      if ((planned ?? 0) < 0 || contributed < 0) throw new Error('Enter nonnegative contribution amounts.');
      if (repeats && planned === null) throw new Error('Enter an amount to repeat or enter zero to stop a repeating target.');
      if (!repeats && row.override === null && planned === row.scheduled) planned = null;
      const saved = await this.saveSetting('/budget-contributions/' + encodeURIComponent(row.goalId), {
        month: this.month(), currency: this.currency(), planned, contributed, repeats,
      }, 'Contribution saved.');
      if (saved) this.contributionEditor.set(null);
    } catch (error) { this.status.set(errorText(error)); }
  }

  private async saveSetting(path: string, body: unknown, message: string): Promise<boolean> {
    if (this.saving() || !this.store.canEdit()) return false;
    const key = this.key();
    this.saving.set(true);
    this.status.set('');
    try {
      await this.store.api.profile(this.store.activeId(), 'PUT', path, body);
      if (key !== this.key()) return false;
      await this.load();
      if (key !== this.key()) return false;
      this.status.set(message);
      return true;
    } catch (error) {
      if (key === this.key()) this.status.set(errorText(error));
      return false;
    } finally { this.saving.set(false); }
  }

  edit(categoryId: string, amount: number, kind: BudgetKind): void {
    this.status.set('');
    this.editor.set({categoryId, kind, value: amount ? (amount / 100).toFixed(2) : ''});
  }

  flipAmountSign(field: HTMLInputElement): void {
    const value = field.value.trim();
    field.value = value.startsWith('-') ? value.slice(1) : '-' + value;
    field.focus();
  }

  async saveBudget(id: string, value: string, kind: BudgetKind): Promise<void> {
    if (this.saving() || !this.store.canEdit()) return;
    let amount: number;
    try {
      amount = value.trim() ? minor(value) : 0;
      if (kind === 'income' && amount < 0) throw new Error('An income target must be nonnegative.');
    } catch (error) { this.status.set(errorText(error)); return; }
    const key = this.key();
    this.saving.set(true);
    this.status.set('');
    try {
      if (this.store.live) {
        await this.store.api.profile(this.store.activeId(), 'PUT', '/budgets/' + encodeURIComponent(id),
          {month: this.month(), currency: this.currency(), amount});
      } else {
        const budget = {categoryId: id, amount, kind, name: this.categoryName(id), archived: false};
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
