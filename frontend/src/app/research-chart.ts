import { Component, computed, input, signal } from '@angular/core';

export interface ResearchPoint {
  label: string;
  values: (number | null)[];
}

const chartColors = ['var(--chart-line)', 'var(--research-gold)', 'var(--research-blue)', 'var(--research-purple)'];
let nextChart = 0;

@Component({
  selector: 'daymark-research-chart',
  template: `
    @if (layout(); as graph) {
      <figure [attr.aria-label]="label()">
        @if (series().length > 1) {
          <div class="legend" aria-label="Chart series">
            @for (name of series(); track name; let i = $index) {
              <button type="button" [attr.aria-pressed]="!hidden().has(i)" (click)="toggle(i)">
                <i [style.background]="color(i)" aria-hidden="true"></i>{{ name }}
              </button>
            }
          </div>
        }
        <div class="chart">
          <svg viewBox="0 0 680 227" preserveAspectRatio="none" role="img" [attr.aria-label]="label()"
            (pointermove)="hover($event)" (pointerleave)="active.set(null)">
            <defs>
              <linearGradient [attr.id]="fillId" x1="0" x2="0" y1="0" y2="1">
                <stop offset="0" stop-color="var(--chart-line)" stop-opacity=".32" />
                <stop offset="1" stop-color="var(--chart-line)" stop-opacity=".02" />
              </linearGradient>
            </defs>
            @for (tick of graph.ticks; track tick.value) {
              <line x1="0" x2="680" [attr.y1]="tick.y" [attr.y2]="tick.y" vector-effect="non-scaling-stroke" class="grid" />
            }
            @if (kind() === 'bar') {
              @for (bar of graph.bars; track bar.key) {
                <rect [attr.x]="bar.x" [attr.y]="bar.y" [attr.width]="bar.width" [attr.height]="bar.height"
                  [attr.fill]="color(bar.series)" rx="3" />
              }
            } @else {
              @for (shape of graph.lines; track shape.index) {
                @if (series().length === 1 && shape.area) {
                  <path [attr.d]="shape.area" [attr.fill]="'url(#' + fillId + ')'" />
                }
                <path [attr.d]="shape.path" [attr.stroke]="color(shape.index)" fill="none" stroke-width="2.4"
                  vector-effect="non-scaling-stroke" stroke-linecap="round" stroke-linejoin="round" />
                @if (points().length < 16) {
                  @for (dot of shape.dots; track dot.x) {
                    <circle [attr.cx]="dot.x" [attr.cy]="dot.y" r="3.5" [attr.fill]="color(shape.index)" />
                  }
                }
              }
            }
            @if (activeIndex(); as cursor) {
              <line [attr.x1]="cursor.x" [attr.x2]="cursor.x" y1="8" y2="218" vector-effect="non-scaling-stroke" class="cursor" />
            }
          </svg>
          <div class="ticks" aria-hidden="true">
            @for (tick of graph.ticks; track tick.value) {
              <span [style.top.%]="tick.y / 2.27">{{ format()(tick.value) }}</span>
            }
          </div>
        </div>
        <div class="labels" aria-hidden="true">
          @for (label of graph.labels; track label.x) { <span [style.left.%]="label.x / 6.8">{{ label.text }}</span> }
        </div>
        @if (activeIndex(); as cursor) {
          <figcaption>
            <strong>{{ cursor.label }}</strong>
            @for (value of cursor.values; track $index; let i = $index) {
              @if (value !== null && !hidden().has(i)) { <span>{{ series()[i] }} {{ format()(value) }}</span> }
            }
          </figcaption>
        }
        @if (showTable()) {
          <details>
            <summary>Chart data</summary>
            <div class="table-frame">
              <table class="data-table" [attr.aria-label]="label() + ' data'">
                <thead><tr><th scope="col">Period</th>
                  @for (seriesLabel of series(); track seriesLabel) { <th scope="col" class="table-number">{{ seriesLabel }}</th> }
                </tr></thead>
                <tbody>
                  @for (row of points(); track $index) {
                    <tr><th scope="row">{{ row.label }}</th>
                      @for (value of row.values; track $index) {
                        <td class="table-number">{{ value === null ? 'No data' : format()(value) }}</td>
                      }
                    </tr>
                  }
                </tbody>
              </table>
            </div>
          </details>
        }
      </figure>
    }
  `,
  styles: `
    :host { display: block; min-width: 0; }
    figure { display: grid; gap: 10px; position: relative; }
    .legend { display: flex; gap: 5px 14px; flex-wrap: wrap; }
    .legend button { border: 0; background: none; color: var(--muted); font: inherit; font-size: .79rem; padding: 4px 0; display: inline-flex; gap: 5px; align-items: center; }
    .legend button[aria-pressed="false"] { opacity: .55; text-decoration: line-through; }
    .legend i { display: inline-block; width: 8px; height: 8px; border-radius: 2px; }
    .chart { position: relative; display: grid; grid-template-columns: minmax(0,1fr) 62px; height: clamp(160px, 24vw, 263px); }
    svg { inline-size: 100%; block-size: 100%; overflow: visible; }
    .grid { stroke: var(--line); }
    .cursor { stroke: var(--muted); stroke-dasharray: 3 4; }
    .ticks { position: relative; color: var(--muted); font-size: .72rem; }
    .ticks span { position: absolute; left: 7px; transform: translateY(-50%); white-space: nowrap; }
    .labels { position: relative; margin-inline-end: 62px; min-height: 17px; color: var(--muted); font-size: .7rem; font-variant-numeric: tabular-nums; }
    .labels span { position: absolute; transform: translateX(-50%); white-space: nowrap; }
    .labels span:first-child { transform: none; }
    .labels span:last-child { transform: translateX(-100%); }
    figcaption { position: absolute; z-index: 1; left: 10px; top: 13%; display: grid; gap: 3px; padding: 9px 12px; font-size: .78rem; background: var(--panel); border: 1px solid var(--line); border-radius: 8px; pointer-events: none; }
    figcaption span { color: var(--muted); }
    summary { width: fit-content; color: var(--teal); font-size: .82rem; cursor: pointer; }
    details .table-frame { max-height: 250px; overflow: auto; margin-block-start: 8px; }
  `,
})
export class ResearchChart {
  readonly label = input.required<string>();
  readonly points = input.required<ResearchPoint[]>();
  readonly series = input.required<string[]>();
  readonly format = input.required<(value: number) => string>();
  readonly kind = input<'line' | 'bar'>('line');
  readonly showTable = input(true);
  readonly hidden = signal(new Set<number>());
  readonly active = signal<number | null>(null);
  readonly fillId = 'research-chart-' + nextChart++;
  readonly color = (i: number) => chartColors[i % chartColors.length];
  readonly activeIndex = computed(() => {
    const index = this.active();
    const point = index === null ? undefined : this.points()[index];
    return point && index !== null ? {...point, x: this.x(index)} : null;
  });

  readonly layout = computed(() => {
    const points = this.points();
    const indices = this.series().map((_, index) => index).filter(index => !this.hidden().has(index));
    const values = points.flatMap(point => indices.map(index => point.values[index]).filter(value => value != null));
    if (!values.length) return null;
    const isBar = this.kind() === 'bar';
    const min = Math.min(...values, ...(isBar ? [0] : []));
    const max = Math.max(...values, ...(isBar ? [0] : []));
    const span = max - min || Math.max(.01, Math.abs(max) * .1);
    const rawStep = span / 4;
    const power = 10 ** Math.floor(Math.log10(rawStep));
    const step = power * ([1, 2, 5, 10].find(value => value * power >= rawStep) ?? 10);
    const lower = Math.floor(min / step) * step - (min === max ? step : 0);
    const upper = Math.ceil(max / step) * step;
    const y = (value: number) => 218 - (value - lower) / (upper - lower) * 210;
    const ticks = Array.from({length: Math.round((upper - lower) / step) + 1}, (_, index) => {
      const value = +(upper - index * step).toPrecision(10);
      return {value, y: y(value)};
    });
    const labelInterval = Math.max(1, Math.ceil(points.length / 5));
    const labels = points.flatMap((point, index) => {
      const last = index === points.length - 1;
      if (index > 0 && !last && (index % labelInterval || index > points.length - labelInterval * .65)) return [];
      return [{x: this.x(index), text: point.label}];
    });
    const lines = indices.map(index => {
      let running = false;
      const dots: {x: number; y: number}[] = [];
      const path = points.map((point, slot) => {
        const value = point.values[index];
        if (value == null) { running = false; return ''; }
        const dot = {x: this.x(slot), y: y(value)};
        dots.push(dot);
        const type = running ? 'L' : 'M';
        running = true;
        return type + dot.x + ' ' + dot.y;
      }).join(' ');
      const area = dots.length === points.length && dots.length > 1 ?
        path + ' L' + dots.at(-1)?.x + ' 218 L' + dots[0].x + ' 218 Z' : null;
      return {index, path, dots, area};
    });
    const slotWidth = 680 / Math.max(1, points.length);
    const width = Math.min(44, slotWidth * .7 / Math.max(1, indices.length));
    const bars = isBar ? points.flatMap((point, slot) => indices.flatMap((index, order) => {
      const value = point.values[index];
      if (value == null) return [];
      const middle = this.x(slot) + (order - (indices.length - 1) / 2) * width;
      return [{key: slot + ':' + index, x: middle - width * .47, y: Math.min(y(0), y(value)),
        height: Math.abs(y(value) - y(0)), width: width * .94, series: index}];
    })) : [];
    return {ticks, labels, lines, bars};
  });

  toggle(index: number): void {
    const current = new Set(this.hidden());
    if (current.has(index)) current.delete(index);
    else if (current.size < this.series().length - 1) current.add(index);
    this.hidden.set(current);
  }

  hover(event: PointerEvent): void {
    const rect = (event.currentTarget as SVGSVGElement).getBoundingClientRect();
    const position = (event.clientX - rect.left) / rect.width * 680;
    const index = this.points().reduce((best, _, current) =>
      Math.abs(this.x(current) - position) < Math.abs(this.x(best) - position) ? current : best, 0);
    this.active.set(index);
  }

  private x(index: number): number {
    const count = this.points().length;
    if (count === 1) return 340;
    return this.kind() === 'bar' ? 680 * (index + .5) / count : 680 * index / (count - 1);
  }
}
