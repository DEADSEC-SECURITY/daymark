import { Injectable, inject, signal } from '@angular/core';
import { money } from './finance';
import { PreviewStore } from './preview-store';
import { dateKey } from './workflow-tools';

interface DayRate { currency: string; date: string }
interface Rates { currency: string; values: Record<string, string | null> }

@Injectable({providedIn: 'root'})
export class CurrencyReadout {
  private readonly store = inject(PreviewStore);
  private readonly rates = signal<Record<string, number | null>>({});
  private readonly pending = new Set<string>();

  async load(days: DayRate[]): Promise<void> {
    const target = this.store.primaryCurrency();
    if (!target) return;
    const loaded = this.rates();
    const distinct = new Map<string, DayRate>();
    for (const day of days) {
      const key = target + '/' + day.currency + '/' + day.date;
      if (day.currency !== target && !(key in loaded) && !this.pending.has(key)) distinct.set(key, day);
    }
    for (const key of distinct.keys()) this.pending.add(key);
    const items = [...distinct.values()];
    try {
      for (let index = 0; index < items.length; index += 500) {
        const response = await this.store.api.request<Rates>('POST', '/api/preferences/currency/rates', {
          days: items.slice(index, index + 500),
        });
        this.rates.update(previous => ({
          ...previous, ...Object.fromEntries(Object.entries(response.values).map(([key, rate]) =>
            [response.currency + '/' + key, rate === null ? null : Number(rate)])),
        }));
      }
    } catch {
      // Amounts keep their native currency when no rate is available.
    } finally {
      for (const key of distinct.keys()) this.pending.delete(key);
    }
  }

  amount(value: number, currency: string, day = dateKey()): number | null {
    const target = this.store.primaryCurrency();
    if (!target) return null;
    if (currency === target) return value;
    const rate = this.rates()[target + '/' + currency + '/' + day];
    return rate ? Math.sign(value) * Math.round(Math.abs(value) * rate) : null;
  }

  label(value: number, currency: string, day?: string, signed = false): string {
    const converted = this.amount(value, currency, day);
    return converted === null ? money(value, signed, currency) : money(converted, signed, this.store.primaryCurrency()!);
  }
}
