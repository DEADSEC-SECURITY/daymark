import { Component, effect, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { Icon } from './icon';
import { LiveApi } from './live-api';
import { Brand } from './ui';

@Component({
  selector: 'daymark-sign-in',
  imports: [Brand, RouterLink, Icon],
  template: `
    <main class="sign-in">
      <section class="sign-in-panel panel">
        <daymark-brand />
        <h1>Sign in to Daymark</h1>
        <p class="secondary">Use your existing account to continue.</p>
        @if (api.enabled) {
          @if (!api.online()) {
            <p class="preview-note" role="status">You’re offline. Connect to sign in and view your finances.</p>
          } @else {
            <a class="button primary" href="/api/auth/login">Continue with Authentik <svg lucideIcon="arrow-right"></svg></a>
            @if (recoveryUrl(); as recovery) {
              <a class="text-action password-recovery" [href]="recovery">Forgot your password?</a>
            }
            @if (api.unavailable()) {
              <p class="preview-note" role="status">Daymark couldn’t check your session.</p>
              <a class="text-action" href="/overview">Try again</a>
            }
          }
        } @else {
          <a class="button primary" routerLink="/overview">Continue with Authentik <svg lucideIcon="arrow-right"></svg></a>
          <p class="preview-note">Preview opens a sample session.</p>
        }
      </section>
    </main>
  `,
})
export default class SignIn {
  readonly api = inject(LiveApi);
  readonly recoveryUrl = signal<string | null>(null);

  constructor() {
    effect(() => {
      if (!this.api.enabled || !this.api.online()) return;
      void this.api.request<{passwordRecoveryUrl: string | null}>('GET', '/api/auth/options')
        .then(options => this.recoveryUrl.set(options.passwordRecoveryUrl))
        .catch(() => this.recoveryUrl.set(null));
    });
  }
}
