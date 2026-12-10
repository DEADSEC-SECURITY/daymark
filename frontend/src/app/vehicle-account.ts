import { Component, OnInit, inject, input, output, signal } from '@angular/core';
import { dateLabel, money, type Account } from './finance';
import { PreviewStore } from './preview-store';
import { VehicleEditor, type Vehicle } from './vehicle-editor';
import { dateKey, errorText, minor } from './workflow-tools';

@Component({
  selector: 'daymark-vehicle-account',
  imports: [VehicleEditor],
  template: `
    @if (vehicle(); as car) {
      <section class="car-detail" aria-label="Vehicle details">
        <div><h3>{{ car.year }} {{ car.make }} {{ car.model }}</h3>
          <p class="secondary">{{ car.country === 'PT' ? 'Portugal' : 'United States' }}
            @if (car.trim) { · {{ car.trim }} }
            @if (car.odometer !== null) { · {{ car.odometer.toLocaleString() }} {{ car.odometerUnit }} }
          </p>
        </div>
        @if (car.soldOn) { <p>Sold {{ dateLabel(car.soldOn, true) }}</p> }
        @else if (car.valuedOn) { <p class="secondary">Manually valued {{ dateLabel(car.valuedOn, true) }}</p> }
        @if (car.equity !== null) { <p>Equity after linked loan <strong>{{ money(car.equity, false, car.currency) }}</strong></p> }
        @else if (car.loanId && !car.soldOn) { <p class="secondary">Equity is unavailable without a loan balance in {{ car.currency }}.</p> }
        @if (store.isOwner() && !car.soldOn) {
          <div class="inline-actions">
            <button type="button" class="button" [disabled]="busy()" (click)="mode.set('value')">Update value</button>
            <button type="button" class="text-action" [disabled]="busy()" (click)="mode.set('details')">Edit details</button>
            <button type="button" class="text-action" [disabled]="busy()" (click)="mode.set('sale')">Mark sold</button>
          </div>
          @if (mode() === 'value' || mode() === 'sale') {
            <form #form class="form-stack" data-defer-pwa-update (submit)="$event.preventDefault(); saveValue(form)">
              <div class="manual-fields">
                @if (mode() === 'value') {
                  <label>Value in {{ car.currency }} <input name="amount" inputmode="decimal" [value]="(car.amount / 100).toFixed(2)" required></label>
                }
                <label>{{ mode() === 'sale' ? 'Sale date' : 'Valuation date' }}
                  <input name="date" type="date" [value]="today" [max]="today" min="1900-01-01" required>
                </label>
              </div>
              @if (mode() === 'sale') { <p class="secondary">The car’s tracked value becomes zero on the sale date. Earlier values stay in history.</p> }
              <div class="inline-actions">
                <button type="submit" class="button primary" [disabled]="busy()">{{ mode() === 'sale' ? 'Confirm sale' : 'Save value' }}</button>
                <button type="button" class="button" [disabled]="busy()" (click)="mode.set(null)">Cancel</button>
              </div>
            </form>
          }
          @if (mode() === 'details') {
            <daymark-vehicle-editor [vehicle]="car" (closed)="mode.set(null)" (saved)="vehicle.set($event); mode.set(null)" />
          }
        }
      </section>
    } @else if (!error()) { <p class="secondary" role="status">Loading vehicle details…</p> }
    @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
  `,
  styles: [`.car-detail { display: grid; gap: 10px; padding-block: 16px; } .car-detail h3, .car-detail p { margin: 0; }`],
})
export class VehicleAccount implements OnInit {
  readonly store = inject(PreviewStore);
  readonly account = input.required<Account>();
  readonly changed = output<void>();
  readonly vehicle = signal<Vehicle | null>(null);
  readonly mode = signal<'details' | 'value' | 'sale' | null>(null);
  readonly error = signal('');
  readonly busy = signal(false);
  readonly today = dateKey();
  readonly dateLabel = dateLabel;
  readonly money = money;
  private readonly profile = this.store.activeId();

  ngOnInit(): void {
    void this.store.api.profile<Vehicle>(this.profile, 'GET', this.path())
      .then(value => this.vehicle.set(value), error => this.error.set(errorText(error)));
  }

  async saveValue(form: HTMLFormElement): Promise<void> {
    if (this.busy() || this.store.activeId() !== this.profile || !this.store.isOwner()) return;
    this.busy.set(true);
    this.error.set('');
    try {
      const data = new FormData(form);
      const sale = this.mode() === 'sale';
      const fields = sale ? {date: data.get('date')} : {date: data.get('date'), amount: minor(String(data.get('amount') ?? ''))};
      const value = await this.store.api.profile<Vehicle>(this.profile, 'PUT', this.path() + (sale ? '/sale' : '/value'), fields);
      if (this.store.activeId() !== this.profile) return;
      this.vehicle.set(value);
      this.mode.set(null);
      this.changed.emit();
    } catch (error) { this.error.set(errorText(error)); }
    finally { this.busy.set(false); }
  }

  private path(): string { return '/vehicles/' + encodeURIComponent(this.account().id); }
}
