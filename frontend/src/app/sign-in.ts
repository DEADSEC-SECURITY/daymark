import { Component, effect, inject, signal } from '@angular/core';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { Icon } from './icon';
import { LiveApi } from './live-api';
import { Brand } from './ui';
import { errorText } from './workflow-tools';

interface Options {local: boolean; sso: boolean; passwordRecoveryUrl: string | null}

@Component({
  selector: 'daymark-sign-in',
  imports: [Brand, RouterLink, Icon],
  host: { '(window:hashchange)': 'openLink()' },
  styles: `
    form { display: grid; gap: 16px; margin-top: 24px; }
    .sign-in-panel form .button { margin-top: 4px; }
    .sign-in-panel form + .button { margin-top: 14px; }
  `,
  template: `
    <main class="sign-in">
      <section class="sign-in-panel panel">
        <daymark-brand />
        <h1>{{ title() }}</h1>
        @if (!api.enabled) {
          <a class="button primary" routerLink="/overview">Open sample dashboard <svg lucideIcon="arrow-right"></svg></a>
          <p class="preview-note">Preview opens a sample session.</p>
        } @else if (!api.online()) {
          <p class="preview-note" role="status">You’re offline. Connect to sign in and view your finances.</p>
        } @else if (options(); as auth) {
          @if (auth.local) {
            @if (forgot()) {
              <p class="secondary">Enter your local account email to request a reset link.</p>
            } @else if (invite || reset || change()) {
              <p class="secondary">{{ invite || reset ? 'Choose a password for your account.' : 'Replace your temporary password to continue.' }}</p>
            }
            <form method="post" data-defer-pwa-update #form (submit)="$event.preventDefault(); submit(form)">
              @if (!invite && !reset) {
                <label class="workflow-field">Email
                  <input type="email" name="email" autocomplete="username" required maxlength="254" [readOnly]="change()">
                </label>
                @if (!forgot()) {
                  <label class="workflow-field" [hidden]="change()">{{ change() ? 'Temporary password' : 'Password' }}
                    <input type="password" name="password" required autocomplete="current-password" [readOnly]="change()">
                  </label>
                }
              }
              @if (invite || reset || change()) {
                <label class="workflow-field">New password
                  <input name="newPassword" type="password" required minlength="15" maxlength="256" autocomplete="new-password">
                  <small>Use at least 15 characters.</small>
                </label>
                <label class="workflow-field">Confirm new password
                  <input name="confirm" type="password" required autocomplete="new-password">
                </label>
              }
              @if (notice()) { <p class="status-note" role="status">{{ notice() }}</p> }
              @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
              <button class="button primary" type="submit" [disabled]="busy()">
                {{ busy() ? 'Please wait…' : action() }}
                <svg lucideIcon="arrow-right"></svg>
              </button>
              @if (invite || reset || forgot() || change()) {
                <a class="text-action" href="/sign-in">Back to sign in</a>
              } @else {
                <button class="text-action" type="button" (click)="recover()" [disabled]="busy()">Forgot password?</button>
              }
            </form>
          }
          @if (auth.sso && !change() && !forgot() && !(auth.local && (invite || reset))) {
            @if (!auth.local) { <p class="secondary">Use your existing account to continue.</p> }
            <a class="button" [class.primary]="!auth.local" href="/api/auth/login">Continue with Authentik <svg lucideIcon="arrow-right"></svg></a>
            @if (auth.passwordRecoveryUrl; as recovery) {
              <a class="text-action password-recovery" [href]="recovery">Forgot your Authentik password?</a>
            }
          }
        } @else if (failed()) {
          <p class="preview-note" role="alert">Daymark couldn’t load sign-in options.</p>
          <button class="text-action" (click)="load()">Try again</button>
        } @else {
          <p class="preview-note" role="status">Loading sign-in options…</p>
        }
      </section>
    </main>
  `,
})
export default class SignIn {
  readonly api = inject(LiveApi);
  readonly options = signal<Options | null>(null);
  private readonly fragment = new URLSearchParams(inject(ActivatedRoute).snapshot.fragment ?? '');
  readonly invite = this.fragment.get('invite');
  readonly reset = this.fragment.get('reset');
  readonly forgot = signal(false);
  readonly notice = signal(inject(ActivatedRoute).snapshot.queryParamMap.get('password') === 'updated'
    ? 'Password updated. Sign in with your new password.' : '');
  readonly change = signal(false);
  readonly busy = signal(false);
  readonly failed = signal(false);
  readonly error = signal('');

  constructor() {
    if (this.invite || this.reset) history.replaceState(history.state, '', location.pathname);
    effect(() => {
      if (this.api.enabled && this.api.online()) void this.load();
    });
  }

  // Following a mail link in an existing sign-in tab only changes the fragment.
  openLink(): void {
    if (/^#(reset|invite)=/.test(location.hash)) location.reload();
  }

  title(): string {
    if (this.forgot()) return 'Forgot password?';
    if (this.invite) return 'Join Daymark';
    return this.reset || this.change() ? 'Set a new password' : 'Sign in to Daymark';
  }

  action(): string {
    if (this.forgot()) return 'Send reset link';
    if (this.reset) return 'Reset password';
    if (this.invite) return 'Accept invitation';
    return this.change() ? 'Save and sign in' : 'Sign in';
  }

  recover(): void {
    this.error.set('');
    this.notice.set('');
    this.forgot.set(true);
  }

  async load(): Promise<void> {
    this.failed.set(false);
    try {
      this.options.set(await this.api.request<Options>('GET', '/api/auth/options'));
    } catch {
      this.failed.set(true);
    }
  }

  async submit(form: HTMLFormElement): Promise<void> {
    if (this.busy()) return;
    const {email, password, newPassword, confirm} = Object.fromEntries(new FormData(form));
    if (newPassword !== confirm) {
      this.error.set('The passwords don’t match.');
      return;
    }
    this.busy.set(true);
    this.error.set('');
    try {
      if (this.forgot()) {
        await this.api.request('POST', '/api/auth/forgot', {email});
        this.forgot.set(false);
        this.notice.set('If your address is verified, check your email for a link valid for 30 minutes. Otherwise ask your administrator for a temporary password.');
        return;
      }
      if (this.reset) {
        await this.api.request('POST', '/api/auth/reset', {token: this.reset, password: newPassword});
        location.replace('/sign-in?password=updated');
        return;
      }
      const result = await this.api.request<{changeRequired?: boolean} | null>('POST',
        this.invite ? '/api/auth/accept' : '/api/auth/local',
        this.invite ? {token: this.invite, password: newPassword} : {email, password, newPassword}, true);
      if (!result) this.error.set('Incorrect email or password.');
      else if (result.changeRequired) this.change.set(true);
      else location.replace('/overview');
    } catch (error) {
      this.error.set(errorText(error));
    } finally {
      this.busy.set(false);
    }
  }
}
