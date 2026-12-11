import { Component, inject } from '@angular/core';
import { Appearance } from './appearance';
import { FormSelect } from './form-select';
import { LegalLinks } from './legal-links';
import { PreviewStore } from './preview-store';

/** Choices that belong to the person signed in, not to one finance profile. */
@Component({
  selector: 'daymark-general-settings',
  imports: [FormSelect, LegalLinks],
  template: `
    <div class="settings-stack settings-narrow">
      <section class="panel settings-card" aria-labelledby="settings-display">
        <header class="panel-heading settings-heading"><h2 id="settings-display">Display</h2></header>
        <div class="settings-row">
          <span><strong id="appearance-label">Appearance</strong>
            <small>Follow this device, or always use light or dark. Daymark remembers the choice on this device.</small></span>
          <div class="segments" role="group" aria-labelledby="appearance-label">
            @for (theme of themes; track theme.value) {
              <button type="button" [attr.aria-pressed]="appearance.theme() === theme.value" (click)="appearance.setTheme(theme.value)">{{ theme.label }}</button>
            }
          </div>
        </div>
        @if (store.currencyDisplay(); as display) {
          <div class="settings-row">
            <span><strong id="primary-currency-label">Primary currency</strong>
              <small id="primary-currency-note">Use the sidebar switch to see amounts converted to this currency. Daymark keeps original currencies and uses the ECB rate for each value’s date.</small></span>
            <daymark-select>
              <select #currency [disabled]="store.changingCurrency()" aria-labelledby="primary-currency-label" aria-describedby="primary-currency-note"
                (change)="store.setCurrencyDisplay(currency.value, display.enabled)">
                @for (code of display.supported; track code) { <option [value]="code" [selected]="code === display.currency">{{ code }}</option> }
              </select>
            </daymark-select>
          </div>
        }
      </section>
      <section class="panel settings-card" aria-labelledby="settings-legal">
        <header class="panel-heading settings-heading"><h2 id="settings-legal">Legal</h2></header>
        <daymark-legal-links />
      </section>
    </div>
  `,
})
export default class GeneralSettings {
  readonly store = inject(PreviewStore);
  readonly appearance = inject(Appearance);
  readonly themes = [{value: 'system', label: 'System'}, {value: 'light', label: 'Light'}, {value: 'dark', label: 'Dark'}];
}
