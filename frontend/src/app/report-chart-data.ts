export type ReportMode = 'cash-flow' | 'spending' | 'income';
export type ChartType = 'sankey' | 'trend' | 'donut' | 'breakdown' | 'treemap';
export type BarLayout = 'grouped' | 'stacked';
export type Flow = 'income' | 'spending';
export type DrillLink = Record<string, string | null>;

export interface ChartDatum {
  id: string;
  label: string;
  value: number;
  link: DrillLink | null;
}

export interface TrendPeriod {
  month: string;
  label: string;
  income: number;
  spending: number;
  fx: number;
  links: Record<Flow, DrillLink>;
  groups: {id: string; income: number; spending: number}[];
}

export const chartNames: Record<ChartType, string> = {
  sankey: 'Flow diagram', trend: 'Trend bars', donut: 'Donut', breakdown: 'Ranked bars', treemap: 'Treemap',
};

export const chartsByMode: Record<ReportMode, ChartType[]> = {
  'cash-flow': ['sankey', 'trend'],
  spending: ['donut', 'trend', 'breakdown', 'treemap'],
  income: ['trend', 'donut', 'breakdown', 'treemap'],
};

export const palette = ['#17604b', '#376e80', '#a45e47', '#746b9c', '#776733', '#497355', '#627580'];

export function positiveSlices(rows: ChartDatum[], limit = 7): ChartDatum[] {
  const sorted = rows.filter(row => row.value > 0).sort((a, b) => b.value - a.value || a.label.localeCompare(b.label));
  if (sorted.length <= limit) return sorted;
  const other = sorted.slice(limit - 1).reduce((sum, row) => sum + row.value, 0);
  return [...sorted.slice(0, limit - 1), {id: 'remaining', label: 'Other', value: other, link: null}];
}

export function donutSlices(rows: ChartDatum[]) {
  const values = positiveSlices(rows);
  const total = values.reduce((sum, row) => sum + row.value, 0);
  let start = 0;
  return values.map((row, index) => {
    const percent = row.value * 100 / total;
    const result = {...row, percent, start, color: palette[index]};
    start += percent;
    return result;
  });
}

interface Bounds { x: number; y: number; width: number; height: number }
interface Tile extends Bounds { row: ChartDatum; color: string }

export function treemap(rows: ChartDatum[]): Tile[] {
  const values = positiveSlices(rows);
  function divide(group: ChartDatum[], bounds: Bounds, pixelsWide: number, pixelsTall: number, index: number): Tile[] {
    if (!group.length) return [];
    if (group.length === 1) return [{...bounds, row: group[0], color: palette[index]}];
    const total = group.reduce((sum, row) => sum + row.value, 0);
    let pivot = 1;
    let first = group[0].value;
    while (pivot < group.length - 1 && Math.abs(total / 2 - first - group[pivot].value) < Math.abs(total / 2 - first)) {
      first += group[pivot++].value;
    }
    const ratio = first / total;
    const {x, y, width, height} = bounds;
    const horizontal = pixelsWide >= pixelsTall;
    const a = horizontal ? {x, y, width: width * ratio, height} : {x, y, width, height: height * ratio};
    const b = horizontal ? {x: x + a.width, y, width: width - a.width, height}
      : {x, y: y + a.height, width, height: height - a.height};
    return [
      ...divide(group.slice(0, pivot), a, horizontal ? pixelsWide * ratio : pixelsWide, horizontal ? pixelsTall : pixelsTall * ratio, index),
      ...divide(group.slice(pivot), b, horizontal ? pixelsWide * (1 - ratio) : pixelsWide, horizontal ? pixelsTall : pixelsTall * (1 - ratio), index + pivot),
    ];
  }
  return divide(values, {x: 0, y: 0, width: 100, height: 100}, 2, 1, 0);
}

const sum = (rows: ChartDatum[]) => rows.reduce((total, row) => total + row.value, 0);

export function refundExchangeTotals(entries: {fx: number}[]) {
  let gains = 0;
  let losses = 0;
  for (const {fx} of entries) {
    if (fx > 0) gains += fx;
    else losses += fx;
  }
  return {gains, losses, net: gains + losses};
}

export function sankey(income: ChartDatum[], spending: ChartDatum[], exchange = refundExchangeTotals([])) {
  const reversals = (rows: ChartDatum[], label: string) => rows.filter(row => row.value < 0)
    .map(row => ({...row, id: label + row.id, label: row.label + ' ' + label, value: -row.value}));
  const incoming = positiveSlices([...income, ...reversals(spending, 'refunds')], 5);
  const outgoing = positiveSlices([...spending, ...reversals(income, 'reversals')], 5);
  // Keep FX separate even when small categories collapse into Other.
  if (exchange.gains) incoming.push({id: 'fx-gain', label: 'Exchange gains', value: exchange.gains, link: null});
  if (exchange.losses) outgoing.push({id: 'fx-loss', label: 'Exchange losses', value: -exchange.losses, link: null});
  const balance = sum(incoming) - sum(outgoing);
  if (balance > 0) outgoing.push({id: 'net', label: 'Net cash retained', value: balance, link: null});
  if (balance < 0) incoming.push({id: 'net', label: 'Cash shortfall', value: -balance, link: null});
  const total = sum(incoming);
  const labelGap = 54;
  const labelInset = labelGap / 2;
  const height = Math.max(246, labelGap * Math.max(incoming.length, outgoing.length));
  const hubHeight = 158;
  const hubY = (height - hubHeight) / 2;
  const scale = total ? hubHeight / total : 0;

  function edges(rows: ChartDatum[], side: 'in' | 'out') {
    let offset = 0;
    const gap = 13;
    const top = hubY - Math.max(0, rows.length - 1) * gap / 2;
    const left = side === 'in';
    const branches = rows.map((row, index) => {
      const branch = top + offset + index * gap;
      const center = hubY + offset;
      const size = row.value * scale;
      offset += size;
      const [x1, y1, x2, y2] = left ? [40, branch, 295, center] : [305, center, 560, branch];
      const curve = (a: number, b: number) => `C ${x1 + 100} ${a},${x2 - 100} ${b},${x2} ${b}`;
      const reverse = `C ${x2 - 100} ${y2 + size},${x1 + 100} ${y1 + size},${x1} ${y1 + size}`;
      const path = `M ${x1} ${y1} ${curve(y1, y2)} V ${y2 + size} ${reverse} Z`;
      const midpoint = branch + size / 2;
      const markerHeight = Math.max(1.5, size);
      return {...row, path, midpoint, markerHeight, x: left ? x1 - 6 : x2, y: midpoint - markerHeight / 2,
        color: row.id === 'net' ? '#756287' : palette[(index + Number(!left)) % palette.length]};
    });
    const labelYs: number[] = [];
    // Keep labels in ribbon order and space out adjacent small flows.
    branches.forEach((edge, index) => {
      labelYs.push(Math.max(edge.midpoint, index ? labelYs[index - 1] + labelGap : labelInset));
    });
    let latest = height - labelInset;
    for (let index = labelYs.length - 1; index >= 0; index--) {
      labelYs[index] = Math.min(labelYs[index], latest);
      latest = labelYs[index] - labelGap;
    }
    return branches.map((edge, index) => {
      const labelY = labelYs[index];
      const guide = left ? `M 0 ${labelY} H 10 L 29 ${edge.midpoint} H 34`
        : `M 566 ${edge.midpoint} H 571 L 590 ${labelY} H 600`;
      return {...edge, labelY, guide};
    });
  }
  return {incoming: edges(incoming, 'in'), outgoing: edges(outgoing, 'out'), total, height, hubY, hubHeight};
}
