import { Component, inject, input } from '@angular/core';
import { RouterLink } from '@angular/router';
import { dateLabel, formatDecimal, formatPrice } from './finance';
import { PreviewStore } from './preview-store';

export type HoldingAmount = 'marketValue' | 'quote' | 'costBasis' | 'unrealizedPnl';

export interface Holding {
  id: string; account: string; accountName: string; symbol: string; description: string; currency: string;
  quantity: string; quote: string | null; marketValue: string; costBasis: string | null;
  unrealizedPnl: string | null; asOf: string; marketUnit?: string; fxRateDate?: string;
  display?: Record<HoldingAmount, string | null> & {currency: string};
  originalValue?: {amount: string; currency: string; recordedAt: string; rateDate: string | null};
  pricing?: 'manual' | 'market' | 'metal' | 'crypto'; assetType?: 'equity' | 'commodity' | 'custom';
}

export function researchCurrency(holding: Holding): string | null {
  if (!/^[A-Z0-9][A-Z0-9.\-]{0,23}$/.test(holding.symbol)) return null;
  if (holding.pricing && (holding.pricing !== 'market' || holding.assetType !== 'equity')) return null;
  return holding.marketUnit || holding.currency;
}

@Component({
  selector: 'daymark-holding-facts',
  imports: [RouterLink],
  template: `
    @let position = asset();
    <p class="secondary">
      {{ position.accountName }} · {{ date(position.asOf, true) }}
      @if (position.fxRateDate) { · USD quote converted to EUR using the ECB rate for {{ date(position.fxRateDate, true) }} }
      @else if (position.pricing) { · {{ position.pricing === 'manual' ? 'Manual value' : 'Market quote' }} }
    </p>
    <dl>
      <div><dt>Quantity</dt><dd>{{ decimal(position.quantity) }}</dd></div>
      <div><dt>{{ position.pricing === 'manual' ? 'Value per unit' : 'Price per unit' }}</dt><dd>{{ price(position.quote, position.currency) }}</dd></div>
      <div><dt>Market value</dt><dd>{{ price(position.marketValue, position.currency) }}</dd></div>
      <div><dt>Cost basis</dt><dd>{{ price(position.costBasis, position.currency) }}</dd></div>
      <div><dt>Unrealized gain or loss</dt><dd>{{ price(position.unrealizedPnl, position.currency, true) }}</dd></div>
    </dl>
    @if (position.originalValue; as original) {
      @if (original.currency !== position.currency) {
        <p class="secondary">Entered at {{ price(original.amount, original.currency) }} per unit on {{ date(original.recordedAt.slice(0, 10), true) }}.</p>
      }
    }
    @if (position.display; as display) {
      @if (display.currency === store.primaryCurrency() && display.currency !== position.currency) {
        <p class="secondary">Market value in {{ display.currency }} · {{ price(display.marketValue, display.currency) }}</p>
      }
    }
    @if (position.pricing) {
      <a class="button" routerLink="/accounts" [queryParams]="{selected: position.account}">Manage this holding</a>
    }
  `,
  styles: `
    :host { display: grid; gap: 10px; min-width: 0; }
    dl { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 125px), 1fr)); gap: 10px; }
    dl div { padding: 10px; border: 1px solid var(--line); border-radius: 9px; }
    dt { color: var(--muted); font-size: .85rem; }
    dd { margin-top: 4px; font-weight: 650; overflow-wrap: anywhere; }
    a { justify-self: start; }
  `,
})
export class HoldingFacts {
  readonly asset = input.required<Holding>();
  readonly store = inject(PreviewStore);
  readonly date = dateLabel;
  readonly decimal = formatDecimal;
  readonly price = formatPrice;
}
