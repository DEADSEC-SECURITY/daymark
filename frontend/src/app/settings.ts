import { Component, inject } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { PreviewStore } from './preview-store';
import { PageTitle } from './ui';
import { FormSelect } from './form-select';

@Component({
  selector: 'daymark-settings',
  imports: [PageTitle, FormSelect, RouterLink, RouterLinkActive, RouterOutlet],
  template: `
    <daymark-page-title title="Settings" [context]="store.profile().name + ' · Finance profile'" />
    @if (store.currencyDisplay(); as display) {
      <section class="panel settings-panel primary-currency-settings" aria-labelledby="primary-currency-label">
        <label class="workflow-field">
          <span id="primary-currency-label">Primary currency</span>
          <daymark-select>
            <select #currency [value]="display.currency" [disabled]="store.changingCurrency()"
              (change)="store.setCurrencyDisplay(currency.value, display.enabled)">
              @for (code of display.supported; track code) { <option [value]="code">{{ code }}</option> }
            </select>
          </daymark-select>
        </label>
        <p class="secondary">Use the sidebar switch to see converted amounts. Daymark keeps original currencies and uses the ECB rate for each value’s date.</p>
      </section>
    }
    @if (store.isOwner()) {
      <nav class="settings-nav" aria-label="Settings sections">
        @for (section of sections; track section.path) {
          <a [routerLink]="section.path" routerLinkActive="active" ariaCurrentWhenActive="page">{{ section.label }}</a>
        }
      </nav>
      <router-outlet />
    } @else {
      <section class="panel settings-panel"><p>This profile is shared with you for viewing.</p></section>
    }
  `,
})
export default class Settings {
  readonly store = inject(PreviewStore);
  readonly sections = [
    {path: 'categories', label: 'Categories'}, {path: 'data', label: 'Data'},
    {path: 'api', label: 'API'}, {path: 'mcp', label: 'MCP'},
  ];
}
