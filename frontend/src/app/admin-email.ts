import { Component, ElementRef, computed, effect, inject, signal, viewChild } from '@angular/core';
import { AdminData, EmailSecurity as Security } from './admin-data';
import { FormSelect } from './form-select';
import { LiveApi } from './live-api';
import { errorText } from './workflow-tools';

@Component({
  selector: 'daymark-admin-email',
  imports: [FormSelect],
  templateUrl: './admin-email.html',
  styleUrl: './admin-settings.css',
})
export default class AdminEmailPage {
  private readonly api = inject(LiveApi);
  private readonly data = inject(AdminData);
  private readonly hostField = viewChild<ElementRef<HTMLInputElement>>('host');
  // The Admin page mounts its sections only after the settings load.
  readonly email = computed(() => this.data.settings()!.email);
  readonly mode = signal<'view' | 'edit' | 'remove'>('view');
  readonly pending = signal<'save' | 'test' | 'remove' | null>(null);
  readonly error = signal('');
  readonly notice = signal('');
  readonly securityLabels: Record<Security, string> = {
    starttls: 'STARTTLS', tls: 'TLS', none: 'None (loopback only)',
  };
  readonly securityOptions = Object.entries(this.securityLabels) as [Security, string][];

  readonly server = computed(() => {
    const {host, port} = this.email();
    return host ? (host.includes(':') ? `[${host}]` : host) + ':' + port : '';
  });
  // An empty password keeps the stored one only while the host and username stay the same.
  readonly keepsPassword = computed(() => this.email().source === 'daymark' && this.email().hasPassword);

  constructor() {
    effect(() => {
      if (this.mode() === 'edit') this.hostField()?.nativeElement.focus();
    });
  }

  show(mode: 'view' | 'edit' | 'remove'): void {
    this.error.set('');
    this.notice.set('');
    this.mode.set(mode);
  }

  async save(form: HTMLFormElement, password: HTMLInputElement): Promise<void> {
    if (this.pending()) return;
    const data = new FormData(form);
    const text = (name: string) => String(data.get(name) ?? '').trim();
    const settings = {
      host: text('host'), port: Number(text('port')), security: text('security'),
      username: text('username'), password: password.value, sender: text('sender'),
    };
    const sent = await this.run('save', () => this.api.request('PUT', '/api/admin/email', settings),
      'Settings saved. Daymark connected to the mail server.');
    password.value = '';
    if (sent) this.mode.set('view');
  }

  async test(): Promise<void> {
    await this.run('test', () => this.api.request('POST', '/api/admin/email/test'),
      'Test email sent to your sign-in address.', false);
  }

  async remove(): Promise<void> {
    await this.run('remove', () => this.api.request('DELETE', '/api/admin/email'), 'Saved settings removed.');
    this.mode.set('view');
  }

  private async run(action: 'save' | 'test' | 'remove', request: () => Promise<unknown>, done: string,
                    reload = true): Promise<boolean> {
    if (this.pending()) return false;
    this.pending.set(action);
    this.error.set('');
    this.notice.set('');
    try {
      await request();
      this.notice.set(done);
      if (reload) await this.data.load();
      return true;
    } catch (error) {
      this.error.set(errorText(error));
      return false;
    } finally {
      this.pending.set(null);
    }
  }
}
