import { FormSelect } from './form-select';
import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { CategorySelect, type CategoryChoice } from './category-select';
import { CategorySymbol } from './category-symbol';
import { categoryLabel, money } from './finance';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { ReportChart } from './report-chart';
import { chartNames, chartsByMode, refundExchangeTotals, type BarLayout, type ChartDatum, type ChartType, type DrillLink, type Flow, type ReportMode } from './report-chart-data';
import { chartKey, monthlyTrend, sampleReport, type Report, type ReportFilters, type ReportGroup, type SavedReport } from './report-data';
import { Modal, PageTitle } from './ui';
import { dateKey, dayLabel, errorText, WorkflowResource } from './workflow-tools';

const rangeMessage = 'Choose a date range of up to two years.';
const allModes = [
  {key: 'cash-flow', label: 'Cash Flow'},
  {key: 'spending', label: 'Spending'},
  {key: 'income', label: 'Income'},
] as const;

@Component({
  selector: 'daymark-reports',
  imports: [FormSelect, CategorySelect, CategorySymbol, Icon, Modal, PageTitle, ReportChart, RouterLink],
  templateUrl: './reports.html',
  styleUrl: './reports.css',
})
export default class Reports {
  readonly store = inject(PreviewStore);
  readonly pageTitle = inject(ActivatedRoute).snapshot.data['cashFlow'] ? 'Cash flow' : 'Reports';
  readonly modes = allModes;
  readonly date = dayLabel;
  readonly dateFormat: Intl.DateTimeFormatOptions = {month: 'short', day: 'numeric', year: 'numeric'};
  readonly chartNames = chartNames;
  readonly presets = [{months: 1, label: 'This month'}, {months: 3, label: '3 months'},
    {months: 6, label: '6 months'}, {months: 12, label: '12 months'}];
  readonly activePreset = signal<number | null>(6);
  readonly mode = signal<ReportMode>('cash-flow');
  readonly chart = signal<ChartType>('sankey');
  readonly bars = signal<BarLayout>('stacked');
  readonly options = computed(() => chartsByMode[this.mode()]);
  readonly selectedFlow = computed<Flow | undefined>(() => {
    const mode = this.mode();
    return mode === 'cash-flow' ? undefined : mode;
  });
  readonly filters = signal(this.initialFilters());
  readonly categoryChoices: CategoryChoice[] = [{value: '', label: 'All categories', icon: 'accounts'},
    {value: 'uncategorized', label: 'Uncategorized'}];
  readonly showFilters = signal(false);
  readonly selected = signal<string | null>(null);
  readonly editor = signal<SavedReport | null>(null);
  readonly confirmRemove = signal(false);
  readonly saved = new WorkflowResource<SavedReport[]>(this.store, () => '/saved-reports');
  private readonly answer = signal<{profile: string; filters: ReportFilters; value: Report} | null>(null);
  private readonly active = computed(() => {
    const current = this.answer();
    return current?.profile === this.store.activeId() ? current : null;
  });
  readonly report = computed(() => this.active()?.value ?? null);
  readonly applied = computed(() => this.active()?.filters ?? null);
  readonly reportCurrency = computed(() => this.report()?.displayCurrency ?? this.applied()?.currency ?? this.filters().currency);
  readonly categoryGrouping = computed(() => {
    const group = this.applied()?.group;
    return group === 'category' || group === 'category_group';
  });
  readonly changedFilters = computed(() => JSON.stringify(this.filters()) !== JSON.stringify(this.applied()));
  readonly loading = signal(false);
  readonly error = signal('');
  readonly rangeError = computed(() => this.error() === rangeMessage);
  private readonly shareFlow = computed<Flow>(() => this.mode() === 'income' ? 'income' : 'spending');
  private readonly shareTotal = computed(() => {
    const flow = this.shareFlow();
    return (this.report()?.rows ?? []).reduce((sum, row) => sum + Math.max(row[flow], 0), 0);
  });
  private revision = 0;
  readonly visibleTotal = computed(() => this.report()?.current[this.selectedFlow() ?? 'net'] ?? 0);
  readonly previousTotal = computed(() => this.report()?.previous[this.selectedFlow() ?? 'net'] ?? 0);
  readonly exchange = computed(() => refundExchangeTotals(this.report()?.refundFx ?? []));
  readonly savingsRate = computed(() => {
    const data = this.report()?.current;
    return data && data.income > 0 ? new Intl.NumberFormat('en-US', {style: 'percent', maximumFractionDigits: 1})
      .format(data.net / data.income) : '—';
  });
  readonly detailRows = computed(() => {
    const metric = this.selectedFlow();
    const rows = this.report()?.rows ?? [];
    if (!metric) return rows.filter(row => row.income || row.spending || row.hasRefund);
    return rows.filter(row => row[metric] !== 0 || (metric === 'spending' && row.hasRefund)).sort((a, b) => b[metric] - a[metric]);
  });
  readonly income = computed(() => this.entries('income'));
  readonly spending = computed(() => this.entries('spending'));
  readonly months = computed(() => {
    const result = this.active();
    return result ? monthlyTrend(result.value, result.filters, this.drill()) : [];
  });
  readonly positiveChartHasAdjustments = computed(() => {
    const flow = this.selectedFlow();
    return flow && this.chart() !== 'trend' && this.detailRows().some(row => row[flow] < 0);
  });

  constructor() {
    effect(() => {
      this.store.activeId();
      this.store.configuredCurrency();
      untracked(() => {
        this.answer.set(null);
        this.editor.set(null);
        this.selected.set(null);
        this.activePreset.set(6);
        this.filters.set(this.initialFilters());
        void this.saved.load();
        void this.run();
      });
    });
  }

  private range(months: number): Pick<ReportFilters, 'start' | 'end'> {
    const now = this.store.live ? new Date() : new Date(2026, 11, 6);
    return {start: dateKey(new Date(now.getFullYear(), now.getMonth() - months + 1, 1)), end: dateKey(now)};
  }

  private initialFilters(): ReportFilters {
    return {...this.range(6), currency: this.store.profile().accounts.find(account => account.currency)?.currency ?? 'USD',
      account_id: null, category_id: null, merchant: '', tag: '', group: 'category'};
  }

  update(change: Partial<ReportFilters>): void {
    this.filters.update(value => ({...value, ...change}));
    if (change.start !== undefined || change.end !== undefined) this.activePreset.set(null);
  }

  usePreset(months: number): void {
    this.update(this.range(months));
    this.activePreset.set(months);
    void this.run();
  }

  setGroup(group: ReportGroup): void {
    this.update({group});
    void this.run();
  }

  chooseMode(mode: ReportMode): void {
    if (mode === this.mode()) return;
    this.mode.set(mode);
    this.chart.set(chartsByMode[mode][0]);
  }

  chooseChart(value: string): void {
    const chart = this.options().find(type => type === value);
    if (chart) this.chart.set(chart);
  }

  categoryName(id: string): string {
    const category = this.categoryEntry(id);
    return category?.group ? category.name : categoryLabel(this.store.profile().categories, id);
  }

  categoryEntry(id: string | null) {
    return this.store.profile().categories.find(entry => entry.id === id);
  }

  groupLabel(): string {
    return {category: 'Category', category_group: 'Category group', account: 'Account', merchant: 'Merchant', tag: 'Tag'}[
      this.applied()?.group ?? 'category'];
  }

  figure(value: number, signed = false): string { return money(value, signed, this.reportCurrency()); }

  async run(event?: Event): Promise<void> {
    event?.preventDefault();
    const profile = this.store.activeId();
    if (!profile) return;
    const filters = {...this.filters()};
    const request = ++this.revision;
    this.loading.set(true);
    this.error.set('');
    try {
      const days = (Date.parse(filters.end) - Date.parse(filters.start)) / 86_400_000;
      if (!(days >= 0 && days <= 730) || filters.start < '1900-01-01' || filters.end > '2200-12-31') {
        throw new Error(rangeMessage);
      }
      const body = {...filters, currency: this.store.configuredCurrency(), convert_currency: true};
      const value = this.store.live ? await this.store.api.profile<Report>(profile, 'POST', '/reports/query', body)
        : sampleReport(this.store.profile(), filters);
      if (request === this.revision && profile === this.store.activeId()) {
        this.answer.set({profile, filters, value});
        if (event) this.showFilters.set(false);
      }
    } catch (error) {
      if (request === this.revision && profile === this.store.activeId()) this.error.set(errorText(error));
    } finally {
      if (request === this.revision) this.loading.set(false);
    }
  }

  drill(key?: string | null, flow?: Flow): DrillLink {
    const filters = this.applied() ?? this.filters();
    const groupedCategory = filters.group === 'category' || (filters.group === 'category_group' && !filters.category_id);
    const converted = this.report()?.displayCurrency;
    return {start: filters.start, end: filters.end, currency: converted ? null : filters.currency,
      posted_only: converted ? 'true' : null, merchant: filters.merchant || null,
      category: key !== undefined && groupedCategory ? (key ?? 'uncategorized') : filters.category_id,
      account: key && filters.group === 'account' ? key : filters.account_id,
      exact_merchant: key && filters.group === 'merchant' ? key : null,
      tag: filters.tag?.trim() || null,
      primary_tag: key !== undefined && filters.group === 'tag' ? key ?? '' : null,
      flow: flow ?? null};
  }

  rowLabel(key: string | null): string {
    const group = this.applied()?.group;
    if (group === 'merchant') return key ?? 'Unknown merchant';
    if (group === 'tag') return key ?? 'Untagged';
    if (group === 'account') return this.store.profile().accounts.find(account => account.id === key)?.name ?? 'Account';
    return key ? this.categoryName(key) : 'Uncategorized';
  }

  shareLabel(): string { return this.shareFlow() === 'income' ? 'Share of income' : 'Share of spending'; }

  share(row: {income: number; spending: number}): number {
    const total = this.shareTotal();
    return total > 0 ? Math.max(row[this.shareFlow()], 0) / total : 0;
  }

  percent(value: number): string {
    return new Intl.NumberFormat('en-US', {style: 'percent', maximumFractionDigits: 1}).format(value);
  }

  rowGroup(key: string | null): string {
    if (this.applied()?.group !== 'category') return '';
    const parent = this.categoryEntry(key)?.parentId;
    return parent ? this.categoryEntry(parent)?.name ?? '' : '';
  }

  rowName(key: string | null): string {
    return this.rowGroup(key) ? this.categoryEntry(key)?.name ?? this.rowLabel(key) : this.rowLabel(key);
  }

  describe(draft: SavedReport): string {
    const mode = draft.presentation?.mode ?? 'cash-flow';
    const chart = chartsByMode[mode].find(type => type === draft.presentation?.chart) ?? chartsByMode[mode][0];
    return [allModes.find(entry => entry.key === mode)?.label,
      dayLabel(draft.filters.start, this.dateFormat) + ' – ' + dayLabel(draft.filters.end, this.dateFormat),
      chartNames[chart]].join(' · ');
  }

  private entries(metric: Flow): ChartDatum[] {
    return (this.report()?.rows ?? []).map(row => ({
      id: chartKey(row.key), label: this.rowLabel(row.key), value: row[metric], link: this.drill(row.key, metric),
    }));
  }

  open(report: SavedReport): void {
    this.selected.set(report.id);
    this.filters.set({...report.filters});
    this.activePreset.set(null);
    const mode = report.presentation?.mode ?? 'cash-flow';
    this.mode.set(mode);
    this.chart.set(chartsByMode[mode][0]);
    this.chooseChart(report.presentation?.chart ?? '');
    this.bars.set(report.presentation?.bars ?? 'stacked');
    void this.run();
  }

  openSave(): void {
    const filters = this.applied();
    if (!filters) return;
    const existing = this.saved.data()?.find(item => item.id === this.selected());
    this.manage({id: existing?.id ?? '', name: existing?.name ?? '', filters,
      presentation: {mode: this.mode(), chart: this.chart(), bars: this.bars()}});
  }

  manage(report: SavedReport): void { this.saved.error.set(''); this.confirmRemove.set(false); this.editor.set(report); }

  async save(event: Event, draft: SavedReport, name: string, copy: boolean): Promise<void> {
    event.preventDefault();
    const id = copy ? '' : draft.id;
    const ok = await this.saved.save(id ? 'PUT' : 'POST', '/saved-reports' + (id ? '/' + id : ''),
      {name, filters: draft.filters, presentation: draft.presentation}, 'Report saved.');
    if (ok) this.editor.set(null);
  }

  async remove(draft: SavedReport): Promise<void> {
    if (await this.saved.save('DELETE', '/saved-reports/' + draft.id, undefined, 'Report removed.')) {
      if (this.selected() === draft.id) this.selected.set(null);
      this.editor.set(null);
    }
  }
}
