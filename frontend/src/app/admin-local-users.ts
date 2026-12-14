import { Component, inject, signal } from '@angular/core';
import { AdminData } from './admin-data';
import { LiveApi } from './live-api';
import { errorText } from './workflow-tools';

interface LocalUser {id: string; name: string; email: string; status: string; admin: boolean}
const path = '/api/admin/users';

@Component({
  selector: 'daymark-local-users',
  styleUrl: './admin-settings.css',
  template: `
    <header class="admin-intro">
      <h3>Local users</h3>
      <p class="secondary">Each user starts with a private profile.</p>
    </header>
    @if (resetting(); as user) {
      <form class="admin-key" method="post" data-defer-pwa-update (submit)="$event.preventDefault(); reset(user, password)">
        <label class="workflow-field">Temporary password for {{ user.email }}
          <input #password type="password" required minlength="15" maxlength="256" autocomplete="new-password">
          <small>Use at least 15 characters. This signs the user out and cancels pending reset links. They must replace the password at sign-in.</small>
        </label>
        <div class="admin-actions">
          <button class="button primary" type="submit" [disabled]="busy()">Set temporary password</button>
          <button class="button" type="button" [disabled]="busy()" (click)="show(false)">Cancel</button>
        </div>
      </form>
    } @else if (adding()) {
      <form class="admin-key" method="post" data-defer-pwa-update #form (submit)="$event.preventDefault(); create(form)">
        <div class="admin-fields">
          <label class="workflow-field">Name
            <input type="text" name="name" autocomplete="off" required maxlength="160">
          </label>
          <label class="workflow-field">Email
            <input type="email" name="email" autocomplete="off" required maxlength="254">
          </label>
        </div>
        @if (mail) {
          <div class="admin-actions">
            <label><input type="radio" name="method" [checked]="!temporary()" (change)="temporary.set(false)"> Send email invitation</label>
            <label><input type="radio" name="method" [checked]="temporary()" (change)="temporary.set(true)"> Set temporary password</label>
          </div>
        } @else {
          <p class="secondary admin-note">Email is off. Set a temporary password or configure invitations in Admin → Email.</p>
        }
        @if (temporary()) {
          <label class="workflow-field">Temporary password
            <input name="password" type="password" required minlength="15" maxlength="256" autocomplete="new-password">
            <small>Use at least 15 characters. Share it privately. The user must replace it at first sign-in.</small>
          </label>
        } @else {
          <p class="secondary admin-note">The user will receive a single-use link to set a password within 24 hours.</p>
        }
        <div class="admin-actions">
          <button class="button primary" type="submit" [disabled]="busy()">{{ temporary() ? 'Create user' : 'Send invitation' }}</button>
          <button class="button" type="button" [disabled]="busy()" (click)="show(false)">Cancel</button>
        </div>
      </form>
    } @else {
      <div class="admin-actions"><button class="button primary" [disabled]="busy()" (click)="show(true)">Add user</button></div>
    }
    @if (notice()) { <p class="status-note" role="status">{{ notice() }}</p> }
    @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
    <dl class="admin-facts">
      @for (user of users(); track user.id) {
        <div>
          <dt>{{ user.admin ? 'Administrator' : user.status }}</dt>
          <dd><strong>{{ user.name }}</strong><small>{{ user.email }}</small></dd>
          @if (user.status === 'Invited' || user.status === 'Expired') {
            <dd class="admin-actions">
              @if (mail) { <button class="text-action" [disabled]="busy()" (click)="resend(user)">Resend</button> }
              <button class="text-action" [disabled]="busy()" (click)="revoke(user)">Revoke</button>
            </dd>
          } @else if (!user.admin) {
            <dd class="admin-actions">
              <button class="text-action" [disabled]="busy() || adding() || !!resetting()" (click)="show(false); resetting.set(user)">Reset password</button>
            </dd>
          }
        </div>
      }
    </dl>
  `,
  styles: [':host(:not(li)) { display: grid; gap: 16px; } .admin-facts dd.admin-actions { display: flex; }'],
})
export class AdminLocalUsers {
  private readonly api = inject(LiveApi);
  readonly mail = !!inject(AdminData).settings()?.email.source;
  readonly users = signal<LocalUser[]>([]);
  readonly resetting = signal<LocalUser | null>(null);
  readonly adding = signal(false);
  readonly temporary = signal(!this.mail);
  readonly busy = signal(false);
  readonly error = signal('');
  readonly notice = signal('');

  constructor() { void this.run(); }

  show(open: boolean): void {
    this.resetting.set(null);
    this.adding.set(open);
    this.temporary.set(!this.mail);
    this.error.set('');
    this.notice.set('');
  }

  create(form: HTMLFormElement): void {
    const {name, email, password} = Object.fromEntries(new FormData(form));
    void this.run('POST', '', {name, email, password}, password
      ? 'User created. Share the temporary password privately.' : 'Invitation sent to ' + email + '.');
  }

  reset(user: LocalUser, password: HTMLInputElement): void {
    void this.run('POST', '/' + user.id + '/temporary-password', {password: password.value},
      'Password reset. Share the temporary password privately.');
    password.value = '';
  }

  resend(user: LocalUser): void {
    void this.run('POST', '/' + user.id + '/resend', undefined, 'New invitation sent. The old link has expired.');
  }

  revoke(user: LocalUser): void {
    void this.run('DELETE', '/' + user.id + '/invitation', undefined, 'Invitation revoked.');
  }

  private async run(method?: string, suffix = '', body?: unknown, notice = ''): Promise<void> {
    if (this.busy()) return;
    this.busy.set(true);
    this.error.set('');
    this.notice.set('');
    try {
      if (method) {
        await this.api.request(method, path + suffix, body);
        if (!suffix || suffix.endsWith('/temporary-password')) this.show(false);
        this.notice.set(notice);
      }
      this.users.set(await this.api.request<LocalUser[]>('GET', path));
    } catch (error) {
      this.error.set(errorText(error));
    } finally {
      this.busy.set(false);
    }
  }
}
