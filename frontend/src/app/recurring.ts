import { FormSelect } from './form-select';
import { FormSwitch } from './form-switch';
import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { RouterLink } from '@angular/router';
import { CurrencyReadout } from './currency-readout';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { Modal, PageTitle } from './ui';
import { dateKey, dayLabel, errorText, minor, WorkflowResource } from './workflow-tools';

type Cadence = 'weekly' | 'biweekly' | 'monthly' | 'quarterly' | 'annual';
interface Schedule { id: string; name: string; currency: string; amount: number; cadence: Cadence; anchor: string;
  status: 'active' | 'paused'; detected: boolean; annual_amount?: number }
export interface RecurringEvent extends Schedule {
  date: string;
  payment_status: 'upcoming' | 'awaiting' | 'missed' | 'paid' | 'ambiguous';
  payment: {id: string; date: string; amount: number; price_changed: boolean} | null;
}
interface Suggestion extends Pick<Schedule, 'name' | 'currency' | 'amount' | 'cadence' | 'anchor'> { detection_key: string }
interface Forecast { currency: string; starting: number; ending: number; lowest: number; lowest_on: string; ends_on: string }
interface ScheduleResponse { series: Schedule[]; events: RecurringEvent[]; suggestions: Suggestion[]; forecast: Forecast[] }

@Component({
  selector: 'daymark-recurring',
  imports: [FormSelect, FormSwitch, Icon, Modal, PageTitle, RouterLink],
  template: `
    <daymark-page-title title="Recurring">
      <div class="page-controls">
        @if (resource.data()) {
          <div class="month-stepper" role="group" aria-label="Month">
            <button class="icon-button" type="button" aria-label="Previous month" (click)="shiftMonth(-1)"><svg lucideIcon="chevron-left"></svg></button>
            <input type="month" aria-label="Month" [value]="month()" (change)="setMonth($any($event.target).value)">
            <button class="icon-button" type="button" aria-label="Next month" (click)="shiftMonth(1)"><svg lucideIcon="chevron-right"></svg></button>
          </div>
          <div class="segments" role="group" aria-label="Recurring view">
            <button type="button" [attr.aria-pressed]="view() === 'list'" (click)="view.set('list')">List</button>
            <button type="button" [attr.aria-pressed]="view() === 'calendar'" (click)="view.set('calendar')">Calendar</button>
          </div>
        }
        @if (store.isOwner() && store.live) {
          <button class="button primary" type="button" (click)="open()"><svg lucideIcon="plus"></svg>Add recurring</button>
        }
      </div>
    </daymark-page-title>
    @if (resource.error()) { <p class="form-error" role="alert">{{ resource.error() }}</p> }
    @if (resource.status()) { <p role="status" class="status-note">{{ resource.status() }}</p> }
    @if (resource.loading()) { <p class="empty" role="status">Loading recurring activity…</p> }
    @if (resource.data(); as data) {
      @if (summary(); as totals) {
        <dl class="recurring-summary">
          <div><dt>Going out this month</dt>
            <dd>{{ totals.currency && totals.outCount ? readout.label(totals.out, totals.currency, monthStart(), true) : '—' }}</dd>
            <dd class="note">{{ totals.outCount }} {{ totals.outCount === 1 ? 'payment' : 'payments' }}</dd></div>
          <div><dt>Coming in this month</dt>
            <dd class="inflow">{{ totals.currency && totals.inCount ? readout.label(totals.incoming, totals.currency, monthStart(), true) : '—' }}</dd>
            <dd class="note">{{ totals.inCount }} {{ totals.inCount === 1 ? 'deposit' : 'deposits' }}</dd></div>
          <div><dt>Next up</dt>
            @if (totals.next; as next) {
              <dd>{{ day(next.date) }}</dd>
              <dd class="note">{{ next.name }} · {{ readout.label(next.amount, next.currency, next.date, true) }}</dd>
            } @else {
              <dd>—</dd><dd class="note">Nothing left this month</dd>
            }
          </div>
        </dl>
      }
      <div class="recurring-layout">
        <section class="panel workflow-panel recurring-main">
          <header class="panel-heading"><h2>{{ view() === 'list' ? 'Scheduled in ' + monthTitle() : 'Calendar' }}</h2>
            @if (view() === 'list' && data.events.length) {
              <span class="secondary">{{ data.events.length }} {{ data.events.length === 1 ? 'item' : 'items' }}</span>
            }
          </header>
          @if (view() === 'calendar') {
          <div class="recurring-calendar" aria-label="Recurring calendar">
            @for (name of week; track name) { <span class="calendar-weekday">{{ name }}</span> }
            @for (blank of calendar().padding; track blank) { <span class="calendar-cell calendar-blank" aria-hidden="true"></span> }
            @for (cell of calendar().days; track cell.date) {
              <div class="calendar-cell" [class.calendar-today]="cell.date === today">
                <span>{{ cell.number }}</span>
                @for (event of cell.events; track event.id) {
                  <span class="calendar-event" [title]="event.name + ' · ' + readout.label(event.amount, event.currency, event.date, true)">
                    <b>{{ event.name }}</b> <small>{{ readout.label(event.amount, event.currency, event.date, true) }}</small>
                  </span>
                }
              </div>
            }
          </div>
          } @else {
            <ul class="recurring-agenda">
              @for (event of agenda(); track event.id + event.date) {
                @if (event.todayMark) { <li class="today-mark"><span class="pill">Today · {{ day(today) }}</span></li> }
                <li class="agenda-row" [class.past]="event.past">
                  <time class="date-tile" [attr.datetime]="event.date">
                    <span>{{ day(event.date, {month: 'short'}) }}</span><strong>{{ day(event.date, {day: 'numeric'}) }}</strong>
                  </time>
                  <span class="account-name"><strong>{{ event.name }}</strong>
                    <small>{{ cadenceLabel(event.cadence) }} ·
                      @if (event.payment; as payment) {
                        <a class="text-action" routerLink="/transactions" [queryParams]="{selected: payment.id}">View payment</a>
                        @if (payment.price_changed) { · <span class="pill notice">Amount changed</span> }
                      } @else { {{ paymentLabels[event.payment_status] }} }
                      @if (event.soon) { · {{ event.soon }} }
                    </small></span>
                  <span class="amount" [class.inflow]="event.amount > 0 && !event.past">
                    {{ readout.label(event.payment?.amount ?? event.amount, event.currency, event.payment?.date ?? event.date, true) }}
                  </span>
                </li>
              } @empty { <li class="empty">No recurring activity scheduled this month.</li> }
            </ul>
          }
        </section>
        <div class="recurring-side">
          @if (data.forecast.length) {
            <section class="panel workflow-panel">
              <header class="panel-heading"><h2>30-day cash forecast</h2></header>
              <p class="secondary">Based on cash balances and upcoming recurring activity.</p>
              <ul class="recurring-series">
                @for (row of data.forecast; track row.currency) {
                  <li>
                    <span class="account-name"><strong>{{ row.currency }} · {{ day(row.ends_on) }}</strong>
                      <small [class.negative]="row.lowest < 0">Low of {{ readout.label(row.lowest, row.currency, row.lowest_on, true) }}
                        on {{ day(row.lowest_on) }}</small></span>
                    <strong class="amount">{{ readout.label(row.ending, row.currency, row.ends_on, true) }}</strong>
                  </li>
                }
              </ul>
            </section>
          }
          @if (data.suggestions.length) {
            <section class="recurring-suggestions" aria-labelledby="suggested-recurring">
              <header><h2 id="suggested-recurring">{{ data.suggestions.length }} {{ data.suggestions.length === 1 ? 'suggestion' : 'suggestions' }}</h2>
                <p>Patterns found in your posted transactions</p></header>
              @for (row of data.suggestions; track row.detection_key) {
                <div class="suggestion">
                  <div class="suggestion-head">
                    <span class="account-name"><strong>{{ row.name }}</strong><small>{{ cadenceLabel(row.cadence) }} · estimated {{ label(row.anchor) }}</small></span>
                    <span class="amount">{{ readout.label(row.amount, row.currency, row.anchor, true) }}</span>
                  </div>
                  <div class="form-buttons">
                    <button class="button primary" type="button" [disabled]="resource.saving()" (click)="decide(row, true)">Confirm</button>
                    <button class="button" type="button" [disabled]="resource.saving()" (click)="decide(row, false)">Dismiss</button>
                  </div>
                </div>
              }
            </section>
          }
          <section class="panel workflow-panel">
            <header class="panel-heading"><h2>All recurring</h2>
              @if (data.series.length) { <span class="secondary">{{ seriesCount() }}</span> }
            </header>
            <ul class="recurring-series">
              @for (row of data.series; track row.id) {
                <li [class.past]="row.status === 'paused'">
                  <span class="account-name"><strong>{{ row.name }}</strong>
                    <small>{{ cadenceLabel(row.cadence) }}@if (row.detected) { · detected }
                      @if (row.status === 'paused') { <span class="pill">Paused</span> }
                      @if (row.status === 'active' && row.annual_amount !== undefined && row.amount < 0) {
                        · {{ readout.label(-row.annual_amount, row.currency, row.anchor, true) }}/yr
                      }
                    </small></span>
                  <span class="amount" [class.inflow]="row.amount > 0 && row.status !== 'paused'">{{ readout.label(row.amount, row.currency, row.anchor, true) }}</span>
                  @if (store.isOwner()) {
                    <button class="icon-button" type="button" [attr.aria-label]="'Edit ' + row.name" (click)="open(row)"><svg lucideIcon="edit"></svg></button>
                  }
                </li>
              } @empty { <li class="empty">Confirmed schedules appear here.</li> }
            </ul>
          </section>
        </div>
      </div>
    } @else if (!store.live) {
      <section class="panel workflow-panel"><p class="empty">Sign in to detect repeating payments from your ledger or add a schedule.</p></section>
    }
    @if (editor(); as item) {
      <daymark-modal [title]="item.id ? 'Edit recurring activity' : 'Add recurring activity'" (dismissed)="editor.set(null)">
        <form class="form-stack workflow-form" (submit)="save($event, item, name.value, amount.value, code.value, cadence.value, anchor.value)">
          <div class="segments direction-switch" role="group" aria-label="Direction">
            <button type="button" [attr.aria-pressed]="direction() === 'expense'" (click)="direction.set('expense')">Expense</button>
            <button type="button" [attr.aria-pressed]="direction() === 'income'" (click)="direction.set('income')">Income</button>
          </div>
          <label class="workflow-field">Name<input #name required maxlength="120" [value]="item.name" placeholder="Rent, phone bill, paycheck"></label>
          <div class="form-pair amount-pair">
            <label class="workflow-field">Amount<input #amount required inputmode="decimal" placeholder="0.00" [value]="item.amount ? (absolute(item.amount) / 100).toFixed(2) : ''"></label>
            <label class="workflow-field">Currency<input #code required pattern="[A-Za-z0-9]{1,12}" [value]="item.currency"></label>
          </div>
          <div class="form-pair">
            <label class="workflow-field">Frequency<daymark-select><select #cadence>
              @for (name of cadences; track name) { <option [value]="name" [selected]="name === item.cadence">{{ cadenceLabel(name) }}</option> }
            </select></daymark-select></label>
            <label class="workflow-field">First date<input #anchor type="date" required [value]="item.anchor"></label>
          </div>
          <div class="switch-row"><span id="recurring-pause">Pause schedule</span>
            <button daymarkSwitch [checked]="paused()" aria-labelledby="recurring-pause" (click)="paused.set(!paused())"></button></div>
          @if (editorError() || resource.error()) { <p class="form-error" role="alert">{{ editorError() || resource.error() }}</p> }
          @if (confirmRemove()) {
            <div class="modal-actions remove-confirm" role="alert">
              <strong>Remove this schedule?</strong>
              <span class="inline-actions">
                <button class="button" type="button" [disabled]="resource.saving()" (click)="confirmRemove.set(false)">Keep it</button>
                <button class="button danger" type="button" [disabled]="resource.saving()" (click)="remove(item)">Remove</button>
              </span>
            </div>
          } @else {
            <div class="modal-actions">
              @if (item.id) { <button class="text-action danger-action modal-secondary" type="button" (click)="confirmRemove.set(true)">Remove schedule</button> }
              <button class="button" type="button" (click)="editor.set(null)">Cancel</button>
              <button class="button primary" type="submit" [disabled]="resource.saving()">Save schedule</button>
            </div>
          }
        </form>
      </daymark-modal>
    }
  `,
})
export default class Recurring {
  readonly store = inject(PreviewStore);
  readonly today = dateKey();
  readonly month = signal(this.today.slice(0, 7));
  readonly view = signal<'list' | 'calendar'>('list');
  readonly suggestions = signal(false);
  readonly editor = signal<Schedule | null>(null);
  readonly editorError = signal('');
  readonly confirmRemove = signal(false);
  readonly direction = signal<'expense' | 'income'>('expense');
  readonly paused = signal(false);
  readonly day = dayLabel;
  readonly paymentLabels = { paid: 'Paid', upcoming: 'Scheduled', awaiting: 'Awaiting payment', missed: 'Missed',
    ambiguous: 'Multiple possible matches' };
  readonly monthStart = computed(() => this.month() + '-01');
  readonly monthTitle = computed(() => dayLabel(this.monthStart(), {month: 'long'}));
  /** Counts and single-currency totals for the month's scheduled items, plus the next one due. */
  readonly summary = computed(() => {
    const events = [...(this.resource.data()?.events ?? [])].sort((a, b) => a.date.localeCompare(b.date));
    if (!events.length) return null;
    const currencies = new Set(events.map(event => event.currency));
    const sum = (rows: RecurringEvent[]) => rows.reduce((total, row) => total + row.amount, 0);
    const out = events.filter(event => event.amount < 0);
    const incoming = events.filter(event => event.amount > 0);
    return {currency: currencies.size === 1 ? events[0].currency : '', out: sum(out), outCount: out.length,
      incoming: sum(incoming), inCount: incoming.length,
      next: events.find(event => event.date >= this.today && event.payment_status !== 'paid') ?? null};
  });
  /** The month's items in date order, marking what has passed and where today falls. */
  readonly agenda = computed(() => {
    const events = [...(this.resource.data()?.events ?? [])].sort((a, b) => a.date.localeCompare(b.date));
    const ahead = events.findIndex(event => event.date >= this.today);
    return events.map((event, index) => {
      const days = Math.round((Date.parse(event.date + 'T12:00:00') - Date.parse(this.today + 'T12:00:00')) / 86400000);
      return {...event, past: event.date < this.today, todayMark: index === ahead && ahead > 0,
        soon: index === ahead && days <= 14 ? (days ? days === 1 ? 'tomorrow' : 'in ' + days + ' days' : 'today') : ''};
    });
  });
  readonly seriesCount = computed(() => {
    const series = this.resource.data()?.series ?? [];
    const paused = series.filter(row => row.status === 'paused').length;
    return (series.length - paused) + ' active' + (paused ? ' · ' + paused + ' paused' : '');
  });
  readonly absolute = Math.abs;
  readonly readout = inject(CurrencyReadout);
  readonly week = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
  readonly cadences: Cadence[] = ['weekly', 'biweekly', 'monthly', 'quarterly', 'annual'];
  private readonly period = computed(() => {
    const [year, month] = this.month().split('-').map(Number);
    return {start: this.month() + '-01', end: dateKey(new Date(year, month, 0))};
  });
  readonly resource = new WorkflowResource<ScheduleResponse>(this.store, () => '/recurring?' + new URLSearchParams(this.period()));
  readonly calendar = computed(() => {
    const period = this.period();
    const padding = (new Date(period.start + 'T12:00:00').getDay() + 6) % 7;
    const events = this.resource.data()?.events ?? [];
    return {padding: Array.from({length: padding}, (_, i) => i),
      days: Array.from({length: Number(period.end.slice(-2))}, (_, i) => {
        const date = this.month() + '-' + String(i + 1).padStart(2, '0');
        return {date, number: i + 1, events: events.filter(event => event.date === date)};
      })};
  });

  constructor() {
    effect(() => {
      const data = this.resource.data();
      if (!this.store.primaryCurrency() || !data) return;
      const days = [...data.series, ...data.suggestions].map(row => ({currency: row.currency, date: row.anchor}));
      days.push(...data.events.map(row => ({currency: row.currency, date: row.date})));
      untracked(() => void this.readout.load(days));
    });
    effect(() => {
      this.store.activeId();
      this.month();
      this.editor.set(null);
      this.resource.status.set('');
      untracked(() => void this.resource.load());
    });
  }

  label(value: string): string { return dayLabel(value, {month: 'short', day: 'numeric', weekday: 'short'}); }
  setMonth(value: string): void { if (/^(19\d\d|20\d\d|21\d\d|2200)-(0[1-9]|1[0-2])$/.test(value)) this.month.set(value); }
  cadenceLabel(value: string): string { return value.charAt(0).toUpperCase() + value.slice(1); }
  shiftMonth(step: number): void {
    const [year, month] = this.month().split('-').map(Number);
    const next = new Date(year, month - 1 + step, 1);
    this.setMonth(next.getFullYear() + '-' + String(next.getMonth() + 1).padStart(2, '0'));
  }
  open(row?: Schedule): void {
    this.direction.set(row && row.amount > 0 ? 'income' : 'expense');
    this.paused.set(row?.status === 'paused');
    this.editorError.set('');
    this.resource.error.set('');
    this.confirmRemove.set(false);
    this.editor.set(row ?? {id: '', name: '', amount: 0, cadence: 'monthly', status: 'active',
      anchor: this.today, currency: this.store.profile().accounts.find(account => account.currency)?.currency ?? 'USD', detected: false});
  }

  async decide(row: Suggestion, accept: boolean): Promise<void> {
    await this.resource.save('POST', '/recurring/detect', {detection_key: row.detection_key, accept},
      accept ? 'Schedule confirmed.' : 'Suggestion dismissed.');
  }

  async save(event: Event, item: Schedule, name: string, amount: string, currency: string,
    cadence: string, anchor: string): Promise<void> {
    event.preventDefault();
    this.editorError.set('');
    try {
      const value = minor(amount);
      if (value <= 0) throw new Error('Enter a positive amount and choose a direction.');
      const success = await this.resource.save(item.id ? 'PUT' : 'POST', '/recurring' + (item.id ? '/' + item.id : ''),
        {name, amount: this.direction() === 'income' ? value : -value, cadence, anchor, currency: currency.toUpperCase(),
          status: this.paused() ? 'paused' : 'active'}, 'Schedule saved.');
      if (success) this.editor.set(null);
    } catch (error) { this.editorError.set(errorText(error)); }
  }

  async remove(item: Schedule): Promise<void> {
    if (await this.resource.save('DELETE', '/recurring/' + item.id, undefined, 'Schedule removed.')) this.editor.set(null);
  }
}
