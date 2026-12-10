import { Component, computed, inject } from '@angular/core';
import { AdminData } from './admin-data';
import { Icon } from './icon';

@Component({
  selector: 'daymark-admin-users',
  imports: [Icon],
  styleUrl: './admin-settings.css',
  template: `
    <section class="panel settings-card admin-card admin-page" aria-labelledby="admin-identity-title">
      <header class="admin-intro">
        <h2 id="admin-identity-title">Users and sign-in</h2>
        <p class="secondary">People, groups, and administrator access are managed in Authentik.</p>
      </header>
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
            <small>Granted by the <code>daymark_admin</code> claim. Sign in again to renew it.</small>
          </dd>
        </div>
      </dl>
      <div class="admin-actions">
        <a class="button" [href]="data.settings()?.authentikAdminUrl" target="_blank" rel="noopener noreferrer">Open Authentik<svg lucideIcon="arrow-right" aria-hidden="true"></svg></a>
      </div>
    </section>
  `,
})
export default class AdminUsersPage {
  readonly data = inject(AdminData);
  readonly identityHost = computed(() => {
    try {
      return new URL(this.data.settings()?.authentikAdminUrl ?? '').host;
    } catch {
      return '';
    }
  });
}
