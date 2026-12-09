import { Component, computed, input, signal } from '@angular/core';
import { money } from './finance';
import { dayLabel } from './workflow-tools';

const width = 1000;
const height = 184;
let nextChartId = 0;
const historyOffsets = [182500, 170400, 159000, 151000, 139300, 132200, 137400, 142000,
  126000, 116500, 112000, 113500, 102000, 101500, 87000, 84000, 87200, 67000, 51000,
  48800, 53000, 36200, 18000, 0];
const compactUsd = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 });

@Component({
  selector: 'daymark-net-worth-chart',
  template: `
    <figure class="net-chart" [attr.aria-label]="(history() ? '' : 'Sample ') + label() + ' history'" (pointerleave)="hovered.set(null)">
      <div class="axis-labels" aria-hidden="true">
        @for (tick of plot().ticks; track tick.value) {
          <span [style.top.%]="tick.top">{{ formatAxis(tick.value) }}</span>
        }
      </div>
      <div class="plot" (pointermove)="updatePoint($event)">
        <svg viewBox="0 0 1000 184" preserveAspectRatio="none" role="img"
          [attr.aria-label]="label() + ' ends at ' + money(history()?.at(-1)?.balance ?? netWorth(), false, currency())">
          <defs>
            <linearGradient [attr.id]="fillId" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stop-color="#489775" stop-opacity=".26" />
              <stop offset="1" stop-color="#489775" stop-opacity=".035" />
            </linearGradient>
          </defs>
          @for (tick of plot().ticks; track tick.value) {
            <line x1="0" x2="1000" [attr.y1]="tick.y" [attr.y2]="tick.y" class="chart-grid" vector-effect="non-scaling-stroke"/>
          }
          <path [attr.d]="plot().line + ' L1000 184 L0 184 Z'" [attr.fill]="'url(#' + fillId + ')'" />
          <path [attr.d]="plot().line" fill="none" class="chart-line" vector-effect="non-scaling-stroke"/>
          @if (hovered() !== null) {
            <line [attr.x1]="point().x" [attr.x2]="point().x" y1="0" y2="184" class="chart-cursor" vector-effect="non-scaling-stroke"/>
          }
        </svg>
        <span class="chart-point" [style.left.%]="point().left" [style.top.%]="point().top"></span>
        @if (hovered() !== null) {
          <output class="chart-tooltip" [style.left.%]="tooltipLeft()" [style.top.%]="tooltipTop()">{{ money(point().value, false, currency()) }}</output>
        }
        <div class="month-labels" aria-hidden="true">
          @for (label of plot().months; track label) { <span>{{ label }}</span> }
        </div>
      </div>
    </figure>
  `,
})
export class NetWorthChart {
  readonly fillId = 'worth-fill-' + nextChartId++;
  readonly netWorth = input.required<number>();
  readonly range = input.required<number>();
  readonly history = input<{date: string; balance: number}[] | null>(null);
  readonly currency = input('USD');
  readonly label = input('Net worth');
  readonly money = money;
  readonly hovered = signal<number | null>(null);
  readonly plot = computed(() => {
    const range = this.range();
    const actual = this.history();
    const dates = actual?.map(point => point.date) ?? [];
    const months = actual ? [...new Set(dates.filter((_, index) => index % Math.ceil(dates.length / 5) === 0 || index === dates.length - 1)
      .map(date => dayLabel(date, {month: 'short', year: dates[0]?.slice(0, 4) === date.slice(0, 4) ? undefined : '2-digit'})))] :
      range === 1 ? ['Nov', 'Dec'] : range === 3 ? ['Oct', 'Nov', 'Dec'] : ['Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    const offsets = historyOffsets.slice(range === 1 ? -6 : range === 3 ? -14 : 0);
    const values = actual?.length ? actual.map(point => point.balance) : offsets.map(offset => this.netWorth() - offset);
    const magnitude = Math.max(100, (Math.max(...values) - Math.min(...values)) / 4);
    const scale = 10 ** Math.floor(Math.log10(magnitude));
    const step = scale * ([1, 2, 5, 10].find(unit => unit * scale >= magnitude) ?? 10);
    const span = actual && dates.length > 1 ? new Date(dates[dates.length - 1]).valueOf() - new Date(dates[0]).valueOf() : 0;
    const minimum = Math.floor(Math.min(...values) / step) * step;
    const maximum = Math.ceil((Math.max(...values) + step / 8) / step) * step;
    const y = (value: number) => height * (maximum - value) / (maximum - minimum);
    const points = values.map((value, index) => {
      const left = span ? 100 * (new Date(dates[index]).valueOf() - new Date(dates[0]).valueOf()) / span : 100 * index / Math.max(1, values.length - 1);
      return { value, x: width * left / 100, y: y(value), left, top: 100 * y(value) / height };
    });
    const ticks = Array.from({ length: (maximum - minimum) / step + 1 }, (_, index) => {
      const value = maximum - index * step;
      return { value, y: y(value), top: 100 * y(value) / height };
    });
    const line = points.reduce((path, point, index) => {
      if (!index) return 'M' + point.x + ' ' + point.y;
      const previous = points[index - 1];
      const middle = (previous.x + point.x) / 2;
      return path + ' C' + middle + ' ' + previous.y + ', ' + middle + ' ' + point.y + ', ' + point.x + ' ' + point.y;
    }, '');
    return { points, ticks, line, months };
  });
  readonly point = computed(() => {
    const points = this.plot().points;
    return points[Math.min(this.hovered() ?? points.length - 1, points.length - 1)];
  });
  readonly tooltipLeft = computed(() => Math.min(87, Math.max(12, this.point().left)));
  readonly tooltipTop = computed(() => Math.max(4, this.point().top - 19));

  formatAxis(cents: number): string {
    if (this.currency() === 'USD') return compactUsd.format(cents / 100);
    return money(cents, false, this.currency()).replace(/\.00$/, '');
  }

  updatePoint(event: PointerEvent): void {
    const bounds = (event.currentTarget as HTMLElement).getBoundingClientRect();
    const position = (event.clientX - bounds.left) / bounds.width;
    const percent = 100 * position;
    const points = this.plot().points;
    const current = points.reduce((nearest, point, index) =>
      Math.abs(point.left - percent) < Math.abs(points[nearest].left - percent) ? index : nearest, 0);
    this.hovered.set(current);
  }
}
