import { Component, ElementRef, computed, effect, inject, signal, viewChild } from '@angular/core';
import { AdminEmail, AdminEmailCard } from './admin-email';
import { dateLabel, formatPrice } from './finance';
import { Icon } from './icon';
import { LiveApi } from './live-api';
import { PageTitle } from './ui';
import { errorText } from './workflow-tools';

interface AdminSettings {
  finnhubSource: 'daymark' | 'server' | null;
  authentikAdminUrl: string;
  email: AdminEmail;
}

interface FinnhubCheck {
  symbol: string;
  quote: {price: string; date: string} | null;
  companyName: string | null;
}

@Component({
  selector: 'daymark-admin-settings',
  imports: [AdminEmailCard, Icon, PageTitle],
  templateUrl: './admin-settings.html',
  styleUrl: './admin-settings.css',
})
export default class AdminSettingsPage {
  private readonly api = inject(LiveApi);
  private readonly keyField = viewChild<ElementRef<HTMLInputElement>>('key');
  readonly settings = signal<AdminSettings | null>(null);
  readonly loadError = signal('');
  readonly pending = signal<'save' | 'test' | null>(null);
  readonly replacing = signal(false);
  readonly result = signal<FinnhubCheck | null>(null);
  readonly error = signal('');
  readonly notice = signal('');
  readonly dateLabel = dateLabel;
  readonly price = formatPrice;

  readonly identityHost = computed(() => {
    try {
      return new URL(this.settings()?.authentikAdminUrl ?? '').host;
    } catch {
      return '';
    }
  });
  readonly plaid = computed(() => {
    const session = this.api.session();
    return {configured: session?.plaidConfigured === true, production: session?.plaidEnvironment === 'production'};
  });

  constructor() {
    effect(() => {
      if (this.replacing()) this.keyField()?.nativeElement.focus();
    });
    void this.load();
  }

  async load(): Promise<void> {
    this.loadError.set('');
    try {
      this.settings.set(await this.api.request<AdminSettings>('GET', '/api/admin/settings'));
    } catch (error) {
      this.loadError.set(errorText(error));
    }
  }

  startReplace(): void {
    this.error.set('');
    this.notice.set('');
    this.replacing.set(true);
  }

  async save(field: HTMLInputElement): Promise<void> {
    if (this.pending() || !field.value.trim()) return;
    const apiKey = field.value.trim();
    this.pending.set('save');
    this.notice.set('');
    this.error.set('');
    this.result.set(null);
    try {
      await this.api.request('PUT', '/api/admin/finnhub', {apiKey});
      this.settings.update(settings => settings ? {...settings, finnhubSource: 'daymark'} : settings);
      this.replacing.set(false);
      this.notice.set('Key saved. Finnhub returned a live quote.');
    } catch (error) {
      this.error.set(errorText(error));
    } finally {
      field.value = '';
      this.pending.set(null);
    }
  }

  async test(): Promise<void> {
    if (this.pending()) return;
    this.pending.set('test');
    this.notice.set('');
    this.error.set('');
    this.result.set(null);
    try {
      this.result.set(await this.api.request<FinnhubCheck>('POST', '/api/admin/finnhub/test'));
    } catch (error) {
      this.error.set(errorText(error));
    } finally {
      this.pending.set(null);
    }
  }
}
