import { Component, ElementRef, computed, effect, inject, input, output, signal, viewChild } from '@angular/core';
import { FormSelect } from './form-select';
import { Icon } from './icon';
import { LiveApi } from './live-api';
import { errorText } from './workflow-tools';

type Security = 'starttls' | 'tls' | 'none';

export interface AdminEmail {
  source: 'daymark' | 'server' | 'brevo' | null;
  host: string | null;
  port: number | null;
  username: string | null;
  sender: string | null;
  security: Security | null;
  hasPassword: boolean;
  workerAvailable: boolean;
}

// The Email card on the Admin page. It shares the page's stylesheet so the card matches its siblings.
@Component({
  selector: 'daymark-admin-email',
  imports: [FormSelect, Icon],
  templateUrl: './admin-email.html',
  styleUrl: './admin-settings.css',
})
export class AdminEmailCard {
  private readonly api = inject(LiveApi);
  private readonly hostField = viewChild<ElementRef<HTMLInputElement>>('host');
  readonly email = input.required<AdminEmail>();
  readonly changed = output<void>();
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
      if (reload) this.changed.emit();
      return true;
    } catch (error) {
      this.error.set(errorText(error));
      return false;
    } finally {
      this.pending.set(null);
    }
  }
}
