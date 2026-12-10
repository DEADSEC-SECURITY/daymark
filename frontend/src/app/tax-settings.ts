import { Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { ActivatedRoute, Router } from '@angular/router';
import type { Account } from './finance';
import { FormSelect } from './form-select';
import { PreviewStore } from './preview-store';
import {
  countries, countryName, incomeLabels, placeDefaults, sampleTaxPlaces, scopeLabels, yearStartLabel,
  type IncomeType, type TaxPlace, type TaxPlaces, type TaxScope,
} from './tax-data';
import { Modal } from './ui';
import { WorkflowResource } from './workflow-tools';

interface Draft { id: string | null; country: string; currency: string; scope: TaxScope; month: string; day: string; }
type Choice = '' | 'include' | 'exclude';

const months = Array.from({length: 12}, (_, index) => ({
  value: String(index + 1).padStart(2, '0'),
  label: new Date(Date.UTC(2001, index, 1)).toLocaleDateString('en-US', {month: 'long', timeZone: 'UTC'}),
}));

@Component({
  selector: 'daymark-tax-settings',
  imports: [FormSelect, Modal],
  template: `
    @if (!store.live) { <p class="status-note" role="status">These are sample tax places. Connect Daymark to your own data to change them.</p> }
    @if (resource.error() && !draft()) { <p class="form-error" role="alert">{{ resource.error() }}</p> }
    @if (resource.status()) { <p class="status-note" role="status">{{ resource.status() }}</p> }
    @if (resource.loading() && !data()) { <p class="secondary" role="status">Loading tax places…</p> }
    @if (data(); as data) {
      <div class="settings-stack">
      <section class="panel settings-card" aria-labelledby="tax-places-title">
        <header class="panel-heading settings-heading">
          <div>
            <h2 id="tax-places-title">Tax places</h2>
            <p class="secondary">Each country you report to gets its own totals on the Taxes page, in its own currency and tax year.</p>
          </div>
          <button class="button" type="button" [disabled]="!store.live || data.places.length >= 6"
            [attr.aria-describedby]="data.places.length >= 6 ? 'tax-places-limit' : null" (click)="add()">Add a tax place</button>
        </header>
        @if (data.places.length >= 6) { <p class="secondary tax-limit" id="tax-places-limit">You can have up to 6 tax places. Remove one to add another.</p> }
        <ul class="workflow-list">
          @for (place of data.places; track place.id) {
            <li>
              <span class="account-name"><strong>{{ country(place.country) }}</strong>
                <small class="secondary">{{ place.currency }} · {{ scopes[place.scope] }} · Tax year starts {{ yearStart(place.yearStart) }}</small></span>
              <span class="tax-place-actions">
                <button class="text-action" type="button" [disabled]="!store.live || resource.saving()" (click)="edit(place)">Edit<span class="sr-only"> {{ country(place.country) }}</span></button>
                <button class="text-action danger-action" type="button" [disabled]="!store.live || resource.saving()" (click)="removing.set(place)">Remove<span class="sr-only"> {{ country(place.country) }}</span></button>
              </span>
            </li>
          } @empty { <li class="empty">Add the countries you file a tax return in.</li> }
        </ul>
      </section>

      @if (data.places.length) {
        <section class="panel settings-card" aria-labelledby="tax-accounts-title">
          <header class="panel-heading settings-heading">
            <div>
              <h2 id="tax-accounts-title">Accounts</h2>
              <p class="secondary">Say where each account is held. A place that covers only its own country counts the accounts held there. You can also always count or never count an account.</p>
            </div>
          </header>
          <div class="table-frame">
            <table class="data-table data-table-stacked" role="table" aria-label="Accounts and the tax places that count them">
              <thead role="rowgroup"><tr role="row">
                <th role="columnheader" scope="col">Account</th>
                <th role="columnheader" scope="col">Held in</th>
                @for (place of data.places; track place.id) { <th role="columnheader" scope="col">{{ country(place.country) }}</th> }
              </tr></thead>
              <tbody role="rowgroup">
                @for (account of accounts(); track account.id) {
                  <tr role="row">
                    <th role="rowheader" scope="row"><span class="account-name"><strong>{{ account.name }}</strong>
                      <small class="secondary">{{ account.institution }}</small></span></th>
                    <td role="cell">
                      <span class="table-mobile-label" aria-hidden="true">Held in</span>
                      <daymark-select><select #held [attr.aria-label]="'Country where ' + account.name + ' is held'"
                        [disabled]="!store.live || resource.saving()" (change)="setCountry(held, account)">
                        <option value="" [selected]="!account.country">Not set</option>
                        @for (item of countryList; track item.code) { <option [value]="item.code" [selected]="item.code === account.country">{{ item.name }}</option> }
                      </select></daymark-select>
                    </td>
                    @for (place of data.places; track place.id) {
                      @let choice = choiceFor(place, 'account', account.id);
                      <td role="cell">
                        <span class="table-mobile-label" aria-hidden="true">{{ country(place.country) }}</span>
                        <daymark-select><select #rule [attr.aria-label]="account.name + ' in ' + country(place.country)"
                          [disabled]="!store.live || resource.saving()" (change)="setRule(rule, choice, place, 'account', account.id)">
                          <option value="" [selected]="choice === ''">{{ counted(place, account) ? 'Counted' : 'Not counted' }}</option>
                          <option value="include" [selected]="choice === 'include'">Always count</option>
                          <option value="exclude" [selected]="choice === 'exclude'">Never count</option>
                        </select></daymark-select>
                      </td>
                    }
                  </tr>
                } @empty {
                  <tr role="row"><td role="cell" class="table-state secondary" [attr.colspan]="data.places.length + 2">Add an account to choose where it counts.</td></tr>
                }
              </tbody>
            </table>
          </div>
        </section>

        <section class="panel settings-card" aria-labelledby="tax-categories-title">
          <header class="panel-heading settings-heading">
            <div>
              <h2 id="tax-categories-title">Income categories</h2>
              <p class="secondary">Choose the kind of income each category holds. The Taxes page groups income by it, and Daymark picks one from the category's name until you do. Income normally follows its account, so set a place only when a category belongs there whatever account it lands in.</p>
            </div>
          </header>
          <div class="table-frame">
            <table class="data-table data-table-stacked" role="table" aria-label="Income categories and the tax places that count them">
              <thead role="rowgroup"><tr role="row">
                <th role="columnheader" scope="col">Category</th>
                <th role="columnheader" scope="col">Kind of income</th>
                @for (place of data.places; track place.id) { <th role="columnheader" scope="col">{{ country(place.country) }}</th> }
              </tr></thead>
              <tbody role="rowgroup">
                @for (category of categories(); track category.id) {
                  @let kind = kindOf(category.id);
                  <tr role="row">
                    <th role="rowheader" scope="row">{{ category.name }}</th>
                    <td role="cell">
                      <span class="table-mobile-label" aria-hidden="true">Kind of income</span>
                      <daymark-select><select #type [attr.aria-label]="'Kind of income in ' + category.name"
                        [disabled]="!store.live || resource.saving()" (change)="setKind(type, kind?.chosen ?? '', category.id)">
                        <option value="" [selected]="!kind?.chosen">Automatic{{ kind ? ' (' + kinds[kind.automatic] + ')' : '' }}</option>
                        @for (item of kindList; track item) { <option [value]="item" [selected]="item === kind?.chosen">{{ kinds[item] }}</option> }
                      </select></daymark-select>
                    </td>
                    @for (place of data.places; track place.id) {
                      @let choice = choiceFor(place, 'category', category.id);
                      <td role="cell">
                        <span class="table-mobile-label" aria-hidden="true">{{ country(place.country) }}</span>
                        <daymark-select><select #rule [attr.aria-label]="category.name + ' in ' + country(place.country)"
                          [disabled]="!store.live || resource.saving()" (change)="setRule(rule, choice, place, 'category', category.id)">
                          <option value="" [selected]="choice === ''">Follows the account</option>
                          <option value="include" [selected]="choice === 'include'">Always count</option>
                          <option value="exclude" [selected]="choice === 'exclude'">Never count</option>
                        </select></daymark-select>
                      </td>
                    }
                  </tr>
                } @empty {
                  <tr role="row"><td role="cell" class="table-state secondary" [attr.colspan]="data.places.length + 2">Add an income category to choose where it counts.</td></tr>
                }
              </tbody>
            </table>
          </div>
        </section>
      }
      </div>

      @if (draft(); as form) {
        <daymark-modal [title]="form.id ? 'Edit tax place' : 'Add a tax place'" (dismissed)="!resource.saving() && draft.set(null)">
          <form class="workflow-form" (submit)="$event.preventDefault(); savePlace(form)">
            <label class="workflow-field">Country
              <daymark-select><select #place required (change)="chooseCountry(place.value)">
                <option value="" [selected]="!form.country" disabled>Choose a country</option>
                @for (item of countryList; track item.code) { <option [value]="item.code" [selected]="item.code === form.country">{{ item.name }}</option> }
              </select></daymark-select>
            </label>
            <label class="workflow-field">Report in
              <daymark-select><select #currency required (change)="patch({currency: currency.value})">
                <option value="" [selected]="!form.currency" disabled>Choose a currency</option>
                @for (code of data.currencies; track code) { <option [value]="code" [selected]="code === form.currency">{{ code }}</option> }
              </select></daymark-select>
              <small class="secondary">Amounts in other currencies use the ECB rate for the day of each transaction.</small>
            </label>
            <label class="workflow-field">What it counts
              <daymark-select><select #scope (change)="patch({scope: $any(scope.value)})">
                <option value="worldwide" [selected]="form.scope === 'worldwide'">{{ scopes.worldwide }}</option>
                <option value="source" [selected]="form.scope === 'source'">{{ scopes.source }}</option>
              </select></daymark-select>
              <small class="secondary">{{ form.scope === 'worldwide'
                ? 'For the country you live in, which usually taxes income from anywhere.'
                : 'For a country that taxes only what you earn or hold there.' }}</small>
            </label>
            <fieldset class="workflow-fieldset">
              <legend>Tax year starts</legend>
              <div class="form-pair">
                <label class="workflow-field">Month
                  <daymark-select><select #month (change)="patch({month: month.value, day: '01'})">
                    @for (item of monthList; track item.value) { <option [value]="item.value" [selected]="item.value === form.month">{{ item.label }}</option> }
                  </select></daymark-select>
                </label>
                <label class="workflow-field">Day
                  <daymark-select><select #day (change)="patch({day: day.value})">
                    @for (value of days(); track value) { <option [value]="value" [selected]="value === form.day">{{ +value }}</option> }
                  </select></daymark-select>
                </label>
              </div>
            </fieldset>
            @if (resource.error()) { <p class="form-error" role="alert">{{ resource.error() }}</p> }
            <div class="modal-actions">
              <button class="button" type="button" [disabled]="resource.saving()" (click)="draft.set(null)">Cancel</button>
              <button class="button primary" type="submit" [disabled]="resource.saving() || !form.country || !form.currency">{{ form.id ? 'Save' : 'Add tax place' }}</button>
            </div>
          </form>
        </daymark-modal>
      }

      @if (removing(); as place) {
        <daymark-modal [title]="'Remove ' + country(place.country) + '?'" (dismissed)="!resource.saving() && removing.set(null)">
          <p>Daymark removes this tax place and the choices you made for it. Your accounts and transactions stay as they are.</p>
          @if (resource.error()) { <p class="form-error" role="alert">{{ resource.error() }}</p> }
          <div class="modal-actions">
            <button class="button" type="button" [disabled]="resource.saving()" (click)="removing.set(null)">Cancel</button>
            <button class="button danger" type="button" [disabled]="resource.saving()" (click)="remove(place)">Remove tax place</button>
          </div>
        </daymark-modal>
      }
    }
  `,
  styles: `
    .tax-place-actions { display: flex; flex: none; gap: 4px 14px; }
    .tax-place-actions .text-action { min-block-size: 44px; }
    .tax-limit { margin: 0 0 4px; font-size: .85rem; }
    /* With many places the name column keeps enough room to read; the table scrolls sideways instead. */
    .data-table th[scope='row'] { min-inline-size: 180px; }
    /* Selects in one column share a width, so the column reads as a column. */
    .data-table daymark-select { display: grid; inline-size: 100%; min-inline-size: 150px; max-inline-size: 240px; }
    /* On a phone each choice takes the full row, so its text is not cut off. */
    @container (max-width: 620px) {
      .data-table-stacked tbody tr > td { grid-column: 1 / -1; }
      .data-table daymark-select { min-inline-size: 0; max-inline-size: none; }
      .data-table th[scope='row'] { min-inline-size: 0; }
    }
  `,
})
export default class TaxSettings {
  readonly store = inject(PreviewStore);
  readonly resource = new WorkflowResource<TaxPlaces>(this.store, () => '/tax-places');
  readonly data = computed(() => this.store.live ? this.resource.data() : sampleTaxPlaces);
  readonly draft = signal<Draft | null>(null);
  readonly removing = signal<TaxPlace | null>(null);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly adding = signal(this.route.snapshot.queryParamMap.has('add'));
  readonly accounts = computed(() => this.store.profile().accounts.filter(account => !account.archived));
  readonly categories = computed(() => this.store.profile().categories.filter(category => category.kind === 'income' && !category.group));
  readonly days = computed(() => {
    const month = Number(this.draft()?.month ?? 1);
    // 2001 is not a leap year, so a tax year can never start on a day that some years lack.
    return Array.from({length: new Date(Date.UTC(2001, month, 0)).getUTCDate()}, (_, index) => String(index + 1).padStart(2, '0'));
  });
  readonly countryList = countries;
  readonly monthList = months;
  readonly scopes = scopeLabels;
  readonly kinds = incomeLabels;
  readonly kindList = Object.keys(incomeLabels) as IncomeType[];
  readonly country = countryName;
  readonly yearStart = yearStartLabel;

  constructor() {
    effect(() => {
      if (this.store.activeId() && this.store.isOwner()) untracked(() => void this.resource.load());
    });
    // "Add a place" on the Taxes page links here with `?add=1`. The form opens once the places have loaded.
    effect(() => {
      const data = this.data();
      if (!this.adding() || !data) return;
      untracked(() => {
        this.adding.set(false);
        void this.router.navigate([], {relativeTo: this.route, queryParams: {}, replaceUrl: true});
        if (this.store.live && data.places.length < 6) this.add();
      });
    });
  }

  add(): void {
    this.resource.error.set('');
    this.draft.set({id: null, country: '', currency: '', scope: this.data()?.places.length ? 'source' : 'worldwide', month: '01', day: '01'});
  }

  edit(place: TaxPlace): void {
    this.resource.error.set('');
    const [month, day] = place.yearStart.split('-');
    this.draft.set({id: place.id, country: place.country, currency: place.currency, scope: place.scope, month, day});
  }

  patch(change: Partial<Draft>): void {
    // An error about the last attempt no longer describes the form once it changes.
    this.resource.error.set('');
    this.draft.update(form => form && {...form, ...change});
  }

  /** A new place starts with its country's usual currency and tax year. An existing place keeps what the owner chose. */
  chooseCountry(code: string): void {
    const form = this.draft();
    if (!form || form.id) return this.patch({country: code});
    const defaults = placeDefaults(code);
    const [month, day] = defaults.yearStart.split('-');
    const currency = defaults.currency && this.data()?.currencies.includes(defaults.currency) ? defaults.currency : '';
    this.patch({country: code, currency, month, day});
  }

  async savePlace(form: Draft): Promise<void> {
    const body = {country: form.country, currency: form.currency, scope: form.scope, year_start: form.month + '-' + form.day};
    const saved = await this.resource.save(form.id ? 'PUT' : 'POST', '/tax-places' + (form.id ? '/' + encodeURIComponent(form.id) : ''),
      body, form.id ? 'Tax place saved.' : 'Tax place added.');
    if (saved) this.draft.set(null);
  }

  async remove(place: TaxPlace): Promise<void> {
    if (await this.resource.save('DELETE', '/tax-places/' + encodeURIComponent(place.id), undefined, 'Tax place removed.')) this.removing.set(null);
  }

  choiceFor(place: TaxPlace, subject: 'account' | 'category', id: string): Choice {
    const rule = this.data()?.rules.find(row => row.placeId === place.id && row.subject === subject && row.subjectId === id);
    return rule ? rule.included ? 'include' : 'exclude' : '';
  }

  /** What the place decides for an account when the owner has made no choice. */
  counted(place: TaxPlace, account: Account): boolean {
    return place.scope === 'worldwide' || account.country === place.country;
  }

  kindOf(categoryId: string) {
    return this.data()?.incomeTypes.find(row => row.categoryId === categoryId);
  }

  /** An empty choice returns the category to the kind Daymark picks from its name. */
  setKind(select: HTMLSelectElement, before: string, categoryId: string): Promise<boolean> {
    return this.choose(select, before, '/categories/' + encodeURIComponent(categoryId) + '/tax-type', {type: select.value || null});
  }

  setRule(select: HTMLSelectElement, before: Choice, place: TaxPlace, subject: 'account' | 'category', id: string): Promise<boolean> {
    return this.choose(select, before, '/tax-places/' + encodeURIComponent(place.id) + '/rules',
      {subject, subject_id: id, included: select.value ? select.value === 'include' : null});
  }

  async setCountry(select: HTMLSelectElement, account: Account): Promise<void> {
    if (await this.choose(select, account.country ?? '', '/accounts/' + encodeURIComponent(account.id) + '/country',
      {country: select.value || null})) await this.store.refresh();
  }

  /** Saves one choice from a table. A choice that could not be saved goes back to what is stored. */
  private async choose(select: HTMLSelectElement, before: string, path: string, body: unknown): Promise<boolean> {
    const saved = await this.resource.save('PUT', path, body, 'Saved.');
    if (!saved) select.value = before;
    return saved;
  }
}
