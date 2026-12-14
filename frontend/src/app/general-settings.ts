import { Component, inject, signal } from '@angular/core';
import { errorText } from './workflow-tools';
import { Appearance } from './appearance';
import { FormSelect } from './form-select';
import { LegalLinks } from './legal-links';
import { PreviewStore } from './preview-store';

/** Choices that belong to the person signed in, not to one finance profile. */
@Component({
  selector: 'daymark-general-settings',
  imports: [FormSelect, LegalLinks],
  template: `
    <div class="settings-stack">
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
      @if (store.api.session()?.local) {
        @if (!store.api.session()?.emailVerified) {
          <section class="panel settings-card" aria-labelledby="verify-email">
            <header class="panel-heading settings-heading"><h2 id="verify-email">Verify login email</h2></header>
            <p class="secondary">Verify your address for password recovery, email reminders and sharing. This requires outgoing email.</p>
            <form class="settings-stack" method="post" (submit)="$event.preventDefault(); verify(code.value)">
              <label class="workflow-field">Verification code
                <input #code autocomplete="one-time-code" required>
              </label>
              <div class="settings-row">
                <button type="button" class="text-action" [disabled]="busy()" (click)="verify()">Send code</button>
                <button type="submit" class="button" [disabled]="busy()">Verify email</button>
              </div>
              @if (verification()) { <p role="status">{{ verification() }}</p> }
            </form>
          </section>
        }
        <section class="panel settings-card" aria-labelledby="settings-password">
          <header class="panel-heading settings-heading"><h2 id="settings-password">Change password</h2></header>
          <form #form data-defer-pwa-update method="post" class="settings-stack" (submit)="$event.preventDefault(); changePassword(form)">
            <label class="workflow-field">Current password
              <input name="password" type="password" autocomplete="current-password" required>
            </label>
            <label class="workflow-field">New password
              <input name="newPassword" type="password" autocomplete="new-password" required minlength="15" maxlength="256">
              <small>Use at least 15 characters. Changing it signs you out on all browsers.</small>
            </label>
            <label class="workflow-field">Confirm new password
              <input name="confirm" type="password" autocomplete="new-password" required>
            </label>
            @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
            <div><button type="submit" class="button primary" [disabled]="busy()">Change password</button></div>
          </form>
        </section>
      }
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
  readonly error = signal('');
  readonly busy = signal(false);

  readonly verification = signal('');

  async verify(code?: string): Promise<void> {
    if (this.busy()) return;
    this.busy.set(true);
    try {
      await this.store.api.request('POST', '/api/auth/verify-email', {code});
      if (code) location.reload();
      else this.verification.set('Check your login email for a code valid for 30 minutes.');
    } catch (error) {
      this.verification.set(errorText(error));
    } finally {
      this.busy.set(false);
    }
  }

  async changePassword(form: HTMLFormElement): Promise<void> {
    if (this.busy()) return;
    const {password, newPassword, confirm} = Object.fromEntries(new FormData(form));
    if (newPassword !== confirm) {
      this.error.set('The passwords don’t match.');
      return;
    }
    this.busy.set(true);
    this.error.set('');
    try {
      await this.store.api.request('POST', '/api/auth/password', {password, newPassword});
      location.replace('/sign-in?password=updated');
    } catch (error) {
      this.error.set(errorText(error));
      this.busy.set(false);
    }
  }

  readonly themes = [{value: 'system', label: 'System'}, {value: 'light', label: 'Light'}, {value: 'dark', label: 'Dark'}];
}
