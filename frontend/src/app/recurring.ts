import { FormSelect } from './form-select';
import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { CurrencyReadout } from './currency-readout';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { Modal, PageTitle } from './ui';
import { dateKey, dayLabel, errorText, minor, WorkflowResource } from './workflow-tools';

type Cadence = 'weekly' | 'biweekly' | 'monthly' | 'quarterly' | 'annual';
interface Schedule { id: string; name: string; currency: string; amount: number; cadence: Cadence; anchor: string;
  status: 'active' | 'paused'; detected: boolean }
export interface RecurringEvent extends Schedule { date: string }
interface Suggestion extends Pick<Schedule, 'name' | 'currency' | 'amount' | 'cadence' | 'anchor'> { detection_key: string }
interface ScheduleResponse { series: Schedule[]; events: RecurringEvent[]; suggestions: Suggestion[] }

@Component({
  selector: 'daymark-recurring',
  imports: [FormSelect, Icon, Modal, PageTitle],
  template: `
    <daymark-page-title title="Recurring">
      @if (store.isOwner() && store.live) {
        <button class="button primary" type="button" (click)="open()"><svg lucideIcon="plus"></svg>Add recurring</button>
      }
    </daymark-page-title>
    @if (resource.error()) { <p class="form-error" role="alert">{{ resource.error() }}</p> }
    @if (resource.status()) { <p role="status" class="status-note">{{ resource.status() }}</p> }
    @if (resource.loading()) { <p class="empty" role="status">Loading recurring activity…</p> }
    @if (resource.data(); as data) {
      @if (data.suggestions.length) {
        <section class="workflow-notice" aria-labelledby="suggested-recurring">
          <div class="panel-heading">
            <div><h2 id="suggested-recurring">Suggested recurring activity</h2>
              <p class="secondary">Review {{ data.suggestions.length }} {{ data.suggestions.length === 1 ? 'pattern' : 'patterns' }} found in posted transactions.</p></div>
            <button class="button" type="button" [attr.aria-expanded]="suggestions()" (click)="suggestions.set(!suggestions())">
              {{ suggestions() ? 'Close suggestions' : 'Review suggestions' }}</button>
          </div>
          @if (suggestions()) {
            <ul class="workflow-list">
              @for (row of data.suggestions; track row.detection_key) {
                <li><div><strong>{{ row.name }}</strong><p class="secondary">{{ label(row.anchor) }} estimated · {{ row.cadence }}</p></div>
                  <span class="amount">{{ readout.label(row.amount, row.currency, row.anchor, true) }}</span>
                  <div class="inline-actions">
                    <button class="button" type="button" [disabled]="resource.saving()" (click)="decide(row, true)">Confirm</button>
                    <button class="text-action" type="button" [disabled]="resource.saving()" (click)="decide(row, false)">Dismiss</button>
                  </div>
                </li>
              }
            </ul>
          }
        </section>
      }
      <div class="workflow-toolbar">
        <div class="segments" role="group" aria-label="Recurring view">
          <button type="button" [attr.aria-pressed]="view() === 'list'" (click)="view.set('list')">List</button>
          <button type="button" [attr.aria-pressed]="view() === 'calendar'" (click)="view.set('calendar')">Calendar</button>
        </div>
        <label class="workflow-field compact-field">Month <input type="month" [value]="month()" (change)="setMonth($any($event.target).value)"></label>
      </div>
      <section class="panel workflow-panel">
        <h2>{{ view() === 'list' ? 'Scheduled activity' : 'Calendar' }}</h2>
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
          <ul class="workflow-list">
            @for (event of data.events; track event.id + event.date) {
              <li class="schedule-row">
                <span class="schedule-date">{{ label(event.date) }}</span>
                <div><strong>{{ event.name }}</strong><p class="secondary">{{ event.cadence }} · {{ event.detected ? 'Estimated' : 'Scheduled' }}</p></div>
                <span class="amount" [class.inflow]="event.amount > 0">{{ readout.label(event.amount, event.currency, event.date, true) }}</span>
              </li>
            } @empty { <li class="empty">No recurring activity scheduled this month.</li> }
          </ul>
        }
      </section>
      <section class="panel workflow-panel">
        <h2>All recurring</h2>
        <ul class="workflow-list">
          @for (row of data.series; track row.id) {
            <li><div><strong>{{ row.name }}</strong><p class="secondary">{{ row.cadence }} · {{ row.status === 'paused' ? 'Paused' : 'Active' }}</p></div>
              <span class="amount">{{ readout.label(row.amount, row.currency, row.anchor, true) }}</span>
              @if (store.isOwner()) {
                <button class="icon-button" type="button" [attr.aria-label]="'Edit ' + row.name" (click)="open(row)"><svg lucideIcon="edit"></svg></button>
              }
            </li>
          } @empty { <li class="empty">Confirmed schedules appear here.</li> }
        </ul>
      </section>
    } @else if (!store.live) {
      <section class="panel workflow-panel"><p class="empty">Sign in to detect repeating payments from your ledger or add a schedule.</p></section>
    }
    @if (editor(); as item) {
      <daymark-modal [title]="item.id ? 'Edit recurring activity' : 'Add recurring activity'" (dismissed)="editor.set(null)">
        <form class="form-stack workflow-form" (submit)="save($event, item, name.value, amount.value, direction.value, code.value, cadence.value, anchor.value, paused.checked)">
          <label class="workflow-field">Name<input #name required maxlength="120" [value]="item.name"></label>
          <div class="form-pair">
            <label class="workflow-field">Amount<input #amount required inputmode="decimal" [value]="item.amount ? (absolute(item.amount) / 100).toFixed(2) : ''"></label>
            <label class="workflow-field">Currency<input #code required pattern="[A-Za-z0-9]{1,12}" [value]="item.currency"></label>
          </div>
          <div class="form-pair">
            <label class="workflow-field">Direction<daymark-select><select #direction><option value="expense" [selected]="item.amount <= 0">Expense</option>
              <option value="income" [selected]="item.amount > 0">Income</option></select></daymark-select></label>
            <label class="workflow-field">Frequency<daymark-select><select #cadence>
              @for (name of cadences; track name) { <option [value]="name" [selected]="name === item.cadence">{{ name }}</option> }
            </select></daymark-select></label>
          </div>
          <label class="workflow-field">Schedule starts<input #anchor type="date" required [value]="item.anchor"></label>
          <label class="check-line"><input #paused type="checkbox" [checked]="item.status === 'paused'"> Pause schedule</label>
          @if (editorError() || resource.error()) { <p class="form-error" role="alert">{{ editorError() || resource.error() }}</p> }
          <div class="modal-actions">
            @if (item.id) {
              @if (confirmRemove()) { <button class="button danger" type="button" [disabled]="resource.saving()" (click)="remove(item)">Confirm removal</button> }
              @else { <button class="text-action" type="button" (click)="confirmRemove.set(true)">Remove schedule</button> }
            }
            <button class="button primary" type="submit" [disabled]="resource.saving()">Save schedule</button>
          </div>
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
  open(row?: Schedule): void {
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

  async save(event: Event, item: Schedule, name: string, amount: string, direction: string, currency: string,
    cadence: string, anchor: string, paused: boolean): Promise<void> {
    event.preventDefault();
    this.editorError.set('');
    try {
      const value = minor(amount);
      if (value <= 0) throw new Error('Enter a positive amount and choose a direction.');
      const success = await this.resource.save(item.id ? 'PUT' : 'POST', '/recurring' + (item.id ? '/' + item.id : ''),
        {name, amount: direction === 'income' ? value : -value, cadence, anchor, currency: currency.toUpperCase(),
          status: paused ? 'paused' : 'active'}, 'Schedule saved.');
      if (success) this.editor.set(null);
    } catch (error) { this.editorError.set(errorText(error)); }
  }

  async remove(item: Schedule): Promise<void> {
    if (await this.resource.save('DELETE', '/recurring/' + item.id, undefined, 'Schedule removed.')) this.editor.set(null);
  }
}
