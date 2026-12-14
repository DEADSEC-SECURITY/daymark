import { Component, computed, inject, signal } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { AdminLocalUsers } from './admin-local-users';
import { AdminData } from './admin-data';
import { Icon } from './icon';
import { LiveApi } from './live-api';
import { errorText } from './workflow-tools';

@Component({
  selector: 'daymark-admin-users',
  imports: [Icon, AdminLocalUsers],
  styleUrl: './admin-settings.css',
  template: `
    <section class="panel settings-card admin-card" aria-labelledby="admin-identity-title">
      <header class="admin-intro">
        <h2 id="admin-identity-title">Users and sign-in</h2>
        @if (identityHost()) { <p class="secondary">Manage SSO users and groups in Authentik.</p> }
      </header>
      @if (data.settings()?.localEnabled) { <daymark-local-users /> }
      <dl class="admin-facts">
        @if (identityHost()) {
          <div>
            <dt>Identity provider</dt>
            <dd><strong>{{ identityHost() }}</strong></dd>
          </div>
        }
        <div>
          <dt>Your admin access</dt>
          <dd>
            <strong>Lasts one hour after you sign in</strong>
            <small>{{ data.settings()?.localSession ? 'Local administrator.' : 'Granted by the daymark_admin claim.' }} Sign in again to renew it.</small>
          </dd>
        </div>
      </dl>
      @if (identityHost()) {
        <div class="admin-actions">
          <a class="button" [href]="data.settings()?.authentikAdminUrl" target="_blank" rel="noopener noreferrer">Open Authentik<svg lucideIcon="arrow-right" aria-hidden="true"></svg></a>
        </div>
      }
      @if (data.settings()?.integrations?.sso; as sso) {
        <dl class="admin-facts">
          <div>
            <dt>Client secret</dt>
            <dd>
              <strong>{{ sso.secretSource === 'daymark' ? 'Saved in Daymark' : 'Server configuration' }}</strong>
              @if (sso.environmentOnly) { <small>The server is configured to manage this secret.</small> }
            </dd>
          </div>
        </dl>
        @if (verified === 'verified') {
          <p class="status-note" role="status">Authentik verified the client secret. Daymark is now using it.</p>
        } @else if (verified === 'failed') {
          <p class="form-error" role="alert">Authentik verification failed. The previous client secret is still in use.</p>
        }
        @if (!sso.environmentOnly) {
          @if (editing()) {
            <form class="admin-key" data-defer-pwa-update (submit)="$event.preventDefault(); verify(secret)">
              <label class="workflow-field">New Authentik client secret
                <input #secret type="password" required maxlength="500" autocomplete="new-password" spellcheck="false" [disabled]="pending()">
                <small>Sign in to Authentik with your administrator account to verify the secret before Daymark uses it.</small>
              </label>
              <div class="admin-actions">
                <button class="button primary" type="submit" [disabled]="pending()">{{ pending() ? 'Opening Authentik…' : 'Verify with Authentik' }}</button>
                <button class="button" type="button" [disabled]="pending()" (click)="edit(false)">Cancel</button>
              </div>
            </form>
          } @else {
            <div class="admin-actions">
              <button class="button" type="button" [disabled]="pending()" (click)="edit(true)">Replace client secret</button>
              @if (sso.secretSource === 'daymark') {
                <button class="text-action" type="button" [disabled]="pending()" (click)="verify()">Verify server secret</button>
              }
            </div>
          }
        }
        @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
      }
    </section>
  `,
})
export default class AdminUsersPage {
  readonly data = inject(AdminData);
  private readonly api = inject(LiveApi);
  readonly verified = inject(ActivatedRoute).snapshot.queryParamMap.get('sso');
  readonly editing = signal(false);
  readonly pending = signal(false);
  readonly error = signal('');
  readonly identityHost = computed(() => {
    try {
      return new URL(this.data.settings()?.authentikAdminUrl ?? '').host;
    } catch {
      return '';
    }
  });

  edit(open: boolean): void {
    this.error.set('');
    this.editing.set(open);
  }

  async verify(field?: HTMLInputElement): Promise<void> {
    if (this.pending()) return;
    const clientSecret = field?.value.trim();
    if (field && !clientSecret) return;
    this.pending.set(true);
    this.error.set('');
    if (field) field.value = '';
    try {
      const payload = field ? {clientSecret} : {useServerSecret: true};
      const result = await this.api.request<{url: string}>('POST', '/api/admin/sso/verify', payload);
      location.assign(result.url);
    } catch (error) {
      this.error.set(errorText(error));
      this.pending.set(false);
    }
  }
}
