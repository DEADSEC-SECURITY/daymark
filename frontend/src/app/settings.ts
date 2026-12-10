import { Component, inject } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { PreviewStore } from './preview-store';
import { PageTitle } from './ui';
import { FormSelect } from './form-select';
import { Appearance } from './appearance';

@Component({
  selector: 'daymark-settings',
  imports: [PageTitle, FormSelect, RouterLink, RouterLinkActive, RouterOutlet],
  template: `
    <daymark-page-title title="Settings" [context]="store.profile().name + ' · Finance profile'">
      <label class="workflow-field settings-currency">Appearance
        <daymark-select><select #theme [value]="appearance.theme()" (change)="appearance.setTheme(theme.value)">
          <option value="system">System</option>
          <option value="light">Light</option>
          <option value="dark">Dark</option>
        </select></daymark-select>
      </label>
      @if (store.currencyDisplay(); as display) {
        <label class="workflow-field settings-currency">
          <span id="primary-currency-label">Primary currency</span>
          <daymark-select>
            <select #currency [value]="display.currency" [disabled]="store.changingCurrency()" aria-describedby="primary-currency-note"
              (change)="store.setCurrencyDisplay(currency.value, display.enabled)">
              @for (code of display.supported; track code) { <option [value]="code">{{ code }}</option> }
            </select>
          </daymark-select>
        </label>
      }
    </daymark-page-title>
    @if (store.isOwner()) {
      <nav class="settings-nav" aria-label="Settings sections">
        @for (section of sections; track section.path) {
          <a [routerLink]="section.path" routerLinkActive="active" ariaCurrentWhenActive="page">{{ section.label }}</a>
        }
      </nav>
      <router-outlet />
    } @else {
      <section class="panel settings-card"><p>This profile is shared with you for viewing.</p></section>
    }
    @if (store.currencyDisplay()) {
      <p class="secondary settings-currency-note" id="primary-currency-note">Use the sidebar switch to see converted amounts. Daymark keeps original currencies and uses the ECB rate for each value’s date.</p>
    }
  `,
})
export default class Settings {
  readonly store = inject(PreviewStore);
  readonly appearance = inject(Appearance);
  readonly sections = [
    {path: 'categories', label: 'Categories'}, {path: 'data', label: 'Data'},
    {path: 'notifications', label: 'Notifications'},
    {path: 'api', label: 'API'}, {path: 'mcp', label: 'MCP'},
  ];
}
