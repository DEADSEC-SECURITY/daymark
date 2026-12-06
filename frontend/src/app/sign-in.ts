import { Component, inject } from '@angular/core';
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
          <a class="button primary" href="/api/auth/login">Continue with Authentik <svg lucideIcon="arrow-right"></svg></a>
          @if (api.unavailable()) { <p class="form-error" role="alert">Daymark’s service is unavailable.</p> }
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
}
