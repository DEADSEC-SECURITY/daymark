import { NgTemplateOutlet } from '@angular/common';
import { Component, computed, input, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { money } from './finance';
import {
  donutSlices, palette, positiveSlices, refundExchangeTotals, sankey, treemap,
  type BarLayout, type ChartDatum, type ChartType, type DrillLink, type Flow, type ReportMode, type TrendPeriod,
} from './report-chart-data';

@Component({
  selector: 'daymark-report-chart',
  imports: [NgTemplateOutlet, RouterLink],
  templateUrl: './report-chart.html',
  styleUrl: './report-chart.css',
})
export class ReportChart {
  readonly chart = input.required<ChartType>();
  readonly mode = input.required<ReportMode>();
  readonly income = input.required<ChartDatum[]>();
  readonly spending = input.required<ChartDatum[]>();
  readonly months = input.required<TrendPeriod[]>();
  readonly currency = input.required<string>();
  readonly total = input.required<number>();
  readonly bars = input.required<BarLayout>();
  readonly lineItems = computed(() => this.mode() === 'income' ? this.income() : this.spending());
  readonly slices = computed(() => donutSlices(this.lineItems()));
  readonly tiles = computed(() => treemap(this.lineItems()));
  readonly ranks = computed(() => positiveSlices(this.lineItems(), 10).sort((a, b) => b.value - a.value));
  readonly exchange = input(refundExchangeTotals([]));
  readonly network = computed(() => sankey(this.income(), this.spending(), this.exchange()));
  readonly highlightedFlow = signal<ChartDatum | null>(null);
  readonly trend = computed(() => {
    const {legend, months} = this.trendSeries();
    const stacked = this.bars() === 'stacked' && legend.length > 1;
    const sets = months.map(month => month.bars.map(bar => bar.amount));
    const ceiling = Math.max(0, ...sets.map(values => stacked
      ? values.reduce((sum, value) => sum + Math.max(0, value), 0) : Math.max(0, ...values)));
    const floor = Math.min(0, ...sets.map(values => stacked
      ? values.reduce((sum, value) => sum + Math.min(0, value), 0) : Math.min(0, ...values)));
    const span = Math.max(1, ceiling - floor);
    return {
      legend, stacked, zero: -100 * floor / span, hasValues: ceiling !== 0 || floor !== 0,
      ticks: [0, 50, 100].map(position => ({position, amount: floor + span * position / 100})),
      months: months.map(({month, bars}) => {
        let above = 0;
        let below = 0;
        return {...month, segments: bars.map(bar => {
          const {amount} = bar;
          const start = stacked ? amount < 0 ? (below += amount) : (above += amount) - amount : Math.min(0, amount);
          return {...bar, start: (start - floor) * 100 / span, height: Math.abs(amount) * 100 / span};
        })};
      }),
    };
  });

  private trendSeries() {
    const months = this.months();
    if (this.mode() === 'cash-flow') {
      const legend: {id: Flow | 'fx'; label: string; color: string}[] = [{id: 'income', label: 'Income', color: palette[0]},
        {id: 'spending', label: 'Spending', color: palette[2]}];
      if (months.some(month => month.fx)) legend.push({id: 'fx', label: 'Exchange gain or loss', color: palette[3]});
      return {legend, months: months.map(month => ({month, bars: legend.map(row => ({
        ...row, amount: month[row.id], link: row.id === 'fx' ? null : month.links[row.id],
      }))}))};
    }

    const flow: Flow = this.mode() === 'income' ? 'income' : 'spending';
    const activity = new Map<string, number>();
    for (const month of months) {
      for (const row of month.groups) activity.set(row.id, (activity.get(row.id) ?? 0) + Math.abs(row[flow]));
    }
    const ranked = this.lineItems().filter(row => activity.get(row.id))
      .sort((a, b) => activity.get(b.id)! - activity.get(a.id)! || a.label.localeCompare(b.label));
    const kept = ranked.length > 5 ? ranked.slice(0, 4) : ranked;
    const keys = new Set(kept.map(row => row.id));
    const legend = kept.map(({id, label}, index) => ({id, label, color: palette[index]}));
    const other = {id: 'other', label: 'Other', color: palette[6]};
    if (kept.length < ranked.length) legend.push(other);

    return {legend, months: months.map(month => {
      const amounts = new Map(month.groups.map(row => [row.id, row[flow]]));
      const bars: {id: string; label: string; color: string; amount: number; link: DrillLink | null}[] = kept.map((row, index) => ({
        ...legend[index], amount: amounts.get(row.id) ?? 0,
        link: {...row.link, start: month.links[flow]['start'], end: month.links[flow]['end']},
      }));
      if (kept.length < ranked.length) {
        const amount = month.groups.reduce((total, row) => total + (keys.has(row.id) ? 0 : row[flow]), 0);
        bars.push({...other, amount, link: null});
      }
      return {month, bars};
    })};
  }

  figure(value: number): string { return money(value, false, this.currency()); }
  axisLabel(value: number): string {
    const code = this.currency();
    return /^[A-Z]{3}$/.test(code) ? new Intl.NumberFormat('en-US', {
      style: 'currency', currency: code, notation: 'compact', maximumFractionDigits: 1, currencyDisplay: 'narrowSymbol',
    }).format(value / 100) : this.figure(value);
  }
  label(row: ChartDatum): string { return row.label + ' · ' + this.figure(row.value); }
}
