import { Component, computed, input, signal } from '@angular/core';
import { money } from './finance';

const width = 1000;
const height = 184;
const historyOffsets = [182500, 170400, 159000, 151000, 139300, 132200, 137400, 142000,
  126000, 116500, 112000, 113500, 102000, 101500, 87000, 84000, 87200, 67000, 51000,
  48800, 53000, 36200, 18000, 0];
const compactUsd = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 });

@Component({
  selector: 'daymark-net-worth-chart',
  template: `
    <figure class="net-chart" aria-label="Sample net worth history" (pointerleave)="hovered.set(null)">
      <div class="axis-labels" aria-hidden="true">
        @for (tick of plot().ticks; track tick.value) {
          <span [style.top.%]="tick.top">{{ formatAxis(tick.value) }}</span>
        }
      </div>
      <div class="plot" (pointermove)="updatePoint($event)">
        <svg viewBox="0 0 1000 184" preserveAspectRatio="none" role="img"
          [attr.aria-label]="'Net worth ends at ' + money(netWorth())">
          <defs>
            <linearGradient id="worth-fill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stop-color="#70c7b3" stop-opacity=".32" />
              <stop offset="1" stop-color="#70c7b3" stop-opacity=".09" />
            </linearGradient>
          </defs>
          @for (tick of plot().ticks; track tick.value) {
            <line x1="0" x2="1000" [attr.y1]="tick.y" [attr.y2]="tick.y" class="chart-grid" vector-effect="non-scaling-stroke"/>
          }
          <path [attr.d]="plot().line + ' L1000 184 L0 184 Z'" fill="url(#worth-fill)" />
          <path [attr.d]="plot().line" fill="none" class="chart-line" vector-effect="non-scaling-stroke"/>
          @if (hovered() !== null) {
            <line [attr.x1]="point().x" [attr.x2]="point().x" y1="0" y2="184" class="chart-cursor" vector-effect="non-scaling-stroke"/>
          }
        </svg>
        <span class="chart-point" [style.left.%]="point().left" [style.top.%]="point().top"></span>
        @if (hovered() !== null) {
          <output class="chart-tooltip" [style.left.%]="tooltipLeft()" [style.top.%]="tooltipTop()">{{ money(point().value) }}</output>
        }
        <div class="month-labels" aria-hidden="true">
          @for (label of plot().months; track label) { <span>{{ label }}</span> }
        </div>
      </div>
    </figure>
  `,
})
export class NetWorthChart {
  readonly netWorth = input.required<number>();
  readonly range = input.required<number>();
  readonly money = money;
  readonly hovered = signal<number | null>(null);
  readonly plot = computed(() => {
    const range = this.range();
    const months = range === 1 ? ['Nov', 'Dec'] : range === 3 ? ['Oct', 'Nov', 'Dec'] : ['Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    const offsets = historyOffsets.slice(range === 1 ? -6 : range === 3 ? -14 : 0);
    const values = offsets.map((offset) => this.netWorth() - offset);
    const step = range === 1 ? 25000 : range === 3 ? 50000 : 100000;
    const minimum = Math.floor(Math.min(...values) / step) * step;
    const maximum = Math.ceil((Math.max(...values) + step / 8) / step) * step;
    const y = (value: number) => height * (maximum - value) / (maximum - minimum);
    const points = values.map((value, index) => {
      const left = 100 * index / (values.length - 1);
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
    return compactUsd.format(cents / 100);
  }

  updatePoint(event: PointerEvent): void {
    const bounds = (event.currentTarget as HTMLElement).getBoundingClientRect();
    const position = (event.clientX - bounds.left) / bounds.width;
    const last = this.plot().points.length - 1;
    this.hovered.set(Math.round(Math.max(0, Math.min(1, position)) * last));
  }
}
