import type { Profile } from './finance';
import type { BarLayout, ChartType, DrillLink, ReportMode } from './report-chart-data';
import { dayLabel } from './workflow-tools';

export type ReportGroup = 'category' | 'category_group' | 'account' | 'merchant' | 'tag';

export interface ReportFilters {
  start: string;
  end: string;
  currency: string;
  account_id: string | null;
  category_id: string | null;
  merchant: string;
  tag?: string;
  group: ReportGroup;
}

export interface Totals { income: number; spending: number; net: number; fx?: number }
export interface RefundFx {
  id: string;
  merchant: string;
  date: string;
  purchaseDate: string;
  basis: number;
  credit: number;
  fx: number;
}
export interface ReportRow extends Totals {
  key: string | null;
  hasRefund?: boolean;
  refunds?: Omit<RefundFx, 'merchant' | 'credit'>[];
}
export interface Report {
  current: Totals;
  previous: Totals & {start: string; end: string};
  rows: ReportRow[];
  trend: (Totals & {month: string; groups: ReportRow[]})[];
  currencies: string[];
  displayCurrency?: string;
  missingRateDays?: number;
  missingRefundRates?: number;
  refundFx?: RefundFx[];
}

export interface ReportPresentation { mode: ReportMode; chart: ChartType; bars: BarLayout }
export interface SavedReport { id: string; name: string; filters: ReportFilters; presentation?: ReportPresentation }

export function monthLabel(value: string): string {
  return dayLabel(value + '-01', {month: 'short', year: '2-digit'});
}

export function chartKey(key: string | null): string { return key === null ? 'uncategorized' : 'key:' + key; }

export function monthlyTrend(report: Report, filters: ReportFilters, base: DrillLink) {
  const known = new Map(report.trend.map(row => [row.month, row]));
  const output = [];
  const cursor = new Date(filters.start.slice(0, 7) + '-01T12:00:00Z');
  const endMonth = filters.end.slice(0, 7);
  for (let month = cursor.toISOString().slice(0, 7); month <= endMonth; month = cursor.toISOString().slice(0, 7)) {
    const first = month + '-01';
    cursor.setUTCMonth(cursor.getUTCMonth() + 1);
    const last = new Date(cursor.getTime() - 86_400_000).toISOString().slice(0, 10);
    const range = {...base, start: first > filters.start ? first : filters.start, end: last < filters.end ? last : filters.end};
    const row = known.get(month);
    output.push({month, label: monthLabel(month), income: row?.income ?? 0, spending: row?.spending ?? 0, fx: row?.fx ?? 0,
      groups: row?.groups.map(group => ({id: chartKey(group.key), income: group.income, spending: group.spending})) ?? [],
      links: {income: {...range, flow: 'income'}, spending: {...range, flow: 'spending'}}});
  }
  return output;
}

function empty(): Totals { return {income: 0, spending: 0, net: 0}; }

export function sampleReport(profile: Profile, filters: ReportFilters): Report {
  const rows = new Map<string | null, ReportRow>();
  const trend = new Map<string, Totals & {month: string; groups: Map<string | null, ReportRow>}>();
  const current = empty();
  const width = Date.parse(filters.end) - Date.parse(filters.start) + 86_400_000;
  const previous = {...empty(),
    start: new Date(Date.parse(filters.start) - width).toISOString().slice(0, 10),
    end: new Date(Date.parse(filters.start) - 86_400_000).toISOString().slice(0, 10)};
  const categories = new Map(profile.categories.map(row => [row.id, row]));
  const query = filters.merchant.trim().toLowerCase();
  for (const row of profile.transactions) {
    if (row.pending || (row.currency ?? 'USD') !== filters.currency || row.date < previous.start || row.date > filters.end ||
      (filters.account_id && row.accountId !== filters.account_id) || !row.merchant.toLowerCase().includes(query) ||
      (filters.tag?.trim() && !(row.tags ?? []).some(tag => tag.toLowerCase() === filters.tag?.trim().toLowerCase()))) continue;
    const validSplit = row.splits?.length && row.splits.reduce((sum, part) => sum + part.amount, 0) === row.amount;
    for (const part of validSplit ? row.splits! : [row]) {
      const category = part.categoryId ? categories.get(part.categoryId) : undefined;
      if (category?.kind === 'transfer' || (!part.categoryId && row.transfer)) continue;
      if (filters.category_id && (filters.category_id === 'uncategorized' ? part.categoryId :
        filters.category_id !== part.categoryId && filters.category_id !== category?.parentId)) continue;
      const income = category?.kind === 'income' || (!part.categoryId && part.amount > 0);
      const apply = (bucket: Totals) => {
        if (income) bucket.income += part.amount;
        else bucket.spending -= part.amount;
        bucket.net += part.amount;
      };
      if (row.date < filters.start) {
        apply(previous);
        continue;
      }
      const key = {category: part.categoryId, category_group: category?.parentId ?? part.categoryId,
        account: row.accountId, merchant: row.merchant, tag: row.tags?.[0]?.toLowerCase() ?? null}[filters.group];
      const bucket = rows.get(key) ?? {key, ...empty()};
      const month = row.date.slice(0, 7);
      const monthly = trend.get(month) ?? {month, ...empty(), groups: new Map()};
      const monthlyGroup = monthly.groups.get(key) ?? {key, ...empty()};
      apply(current);
      apply(bucket);
      apply(monthly);
      apply(monthlyGroup);
      rows.set(key, bucket);
      trend.set(month, monthly);
      monthly.groups.set(key, monthlyGroup);
    }
  }
  return {current, previous, rows: [...rows.values()],
    trend: [...trend.values()].map(row => ({...row, groups: [...row.groups.values()]})),
    currencies: [filters.currency]};
}
