import { Component, OnInit, computed, inject, input, output, signal } from '@angular/core';
import { money } from './finance';
import { FormSelect } from './form-select';
import { manualCurrencies } from './manual-account';
import { PreviewStore } from './preview-store';
import { Modal } from './ui';
import { dateKey, errorText, minor } from './workflow-tools';

export interface Vehicle {
  id: string;
  name: string;
  country: 'US' | 'PT';
  year: number;
  make: string;
  model: string;
  trim: string;
  fuel: string | null;
  condition: string;
  odometer: number | null;
  odometerUnit: 'mi' | 'km';
  loanId: string | null;
  equity: number | null;
  currency: string;
  amount: number;
  valuedOn: string | null;
  soldOn: string | null;
}

interface ProviderOptions { vinLookup: boolean; plateLookup: boolean; estimates: boolean }
interface DetectedCar { year: number; make: string; model: string; trim: string }
interface Estimate { amount: number; currency: string; date: string; source: string }

@Component({
  selector: 'daymark-vehicle-editor',
  imports: [FormSelect, Modal],
  templateUrl: './vehicle-editor.html',
  styles: [`
    .vehicle-lookup { border: 1px solid var(--line); border-radius: 10px; padding: 12px; display: grid; gap: 8px; }
    .lookup-line { display: flex; flex-wrap: wrap; align-items: end; gap: 8px; }
    .lookup-line label { flex: 1 1 130px; }
    .preview-summary { padding: 12px; border-radius: 10px; background: var(--teal-soft); }
    .preview-summary p { margin: 4px 0 0; }
  `],
})
export class VehicleEditor implements OnInit {
  private readonly store = inject(PreviewStore);
  private readonly profile = this.store.activeId();
  private readonly requestId = crypto.randomUUID();
  readonly vehicle = input<Vehicle | null>(null);
  readonly closed = output<void>();
  readonly saved = output<Vehicle>();
  readonly options = signal<ProviderOptions>({vinLookup: false, plateLookup: false, estimates: false});
  readonly country = signal('US');
  readonly estimate = signal<Estimate | null>(null);
  readonly busy = signal(false);
  readonly error = signal('');
  readonly lookupNote = signal('');
  readonly today = dateKey();
  readonly maxYear = new Date().getFullYear() + 1;
  readonly currencies = manualCurrencies;
  readonly currencyForMarket = computed(() => this.country() === 'PT' ? 'EUR' : 'USD');
  readonly loans = computed(() => this.store.profile().accounts.filter(account => account.kind === 'loan' && !account.archived));
  readonly money = money;

  ngOnInit(): void {
    this.country.set(this.vehicle()?.country ?? 'US');
    void this.store.api.profile<ProviderOptions>(this.profile, 'GET', '/vehicles/availability')
      .then(value => this.options.set(value), () => {});
  }

  private specs(form: HTMLFormElement) {
    const data = new FormData(form);
    const odometer = String(data.get('odometer') ?? '');
    return {country: this.country(), year: Number(data.get('year')),
      make: String(data.get('make') ?? '').trim(), model: String(data.get('model') ?? '').trim(),
      odometer: odometer ? Number(odometer) : null, odometer_unit: data.get('odometer_unit'), fuel: data.get('fuel') || null};
  }

  async lookup(form: HTMLFormElement, route: 'decode' | 'plate', identifier: HTMLInputElement, state?: HTMLInputElement): Promise<void> {
    if (!identifier.value.trim() || this.busy()) return;
    await this.run(async () => {
      const body = route === 'decode' ? {vin: identifier.value.trim()} : {plate: identifier.value.trim(), state: state?.value.trim()};
      const result = await this.store.api.profile<DetectedCar>(this.profile, 'POST', '/vehicles/' + route, body);
      if (this.store.activeId() !== this.profile) return;
      for (const [field, value] of Object.entries(result)) {
        const element = form.elements.namedItem(field);
        if (element instanceof HTMLInputElement) element.value = String(value);
      }
      identifier.value = '';
      this.estimate.set(null);
      this.lookupNote.set('Vehicle details filled in. Check the year, model, and trim before saving.');
    });
  }

  async preview(form: HTMLFormElement): Promise<void> {
    this.estimate.set(null);
    await this.run(async () => {
      const body = this.specs(form);
      if (!body.make || !body.model || !body.year) throw new Error('Enter the make, model, and year first.');
      this.estimate.set(await this.store.api.profile<Estimate>(this.profile, 'POST', '/vehicles/estimate', body));
    });
  }

  async save(form: HTMLFormElement): Promise<void> {
    const previous = this.vehicle();
    const fields = new FormData(form);
    await this.run(async () => {
      const details = {...this.specs(form), trim: fields.get('trim'), condition: fields.get('condition'), loan_id: fields.get('loan_id') || null};
      const response = previous
        ? await this.store.api.profile<Vehicle>(this.profile, 'PUT', '/vehicles/' + previous.id + '/details', details)
        : await this.store.api.profile<Vehicle>(this.profile, 'POST', '/vehicles', {...details,
          request_id: this.requestId, name: fields.get('name'), currency: fields.get('currency'),
          amount: minor(String(fields.get('value') ?? '')), date: fields.get('date')});
      if (this.store.activeId() !== this.profile) return;
      if (!previous) await this.store.refresh();
      if (this.store.activeId() === this.profile) this.saved.emit(response);
    });
  }

  private async run(action: () => Promise<void>): Promise<void> {
    if (this.busy() || !this.profile || !this.store.isOwner() || this.store.activeId() !== this.profile) return;
    this.busy.set(true);
    this.error.set('');
    this.lookupNote.set('');
    try { await action(); }
    catch (error) { this.error.set(errorText(error)); }
    finally { this.busy.set(false); }
  }
}
