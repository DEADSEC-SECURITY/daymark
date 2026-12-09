import { Component, inject, signal } from '@angular/core';
import { dateLabel, formatPrice } from './finance';
import { LiveApi } from './live-api';
import { PageTitle } from './ui';
import { errorText } from './workflow-tools';

interface AdminSettings {
  finnhubSource: 'daymark' | 'server' | null;
  authentikAdminUrl: string;
}

interface FinnhubCheck {
  symbol: string;
  quote: {price: string; date: string} | null;
  companyName: string | null;
}

@Component({
  selector: 'daymark-admin-settings',
  imports: [PageTitle],
  templateUrl: './admin-settings.html',
  styles: `
    .admin-settings { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 320px), 1fr)); gap: var(--panel-gap); align-items: start; }
    .admin-settings > section { display: grid; gap: 12px; justify-items: start; padding-bottom: clamp(16px, 1.8vw, 24px); }
    .admin-settings > section > :is(form, ul) { justify-self: stretch; }
    .admin-settings h2 + p { margin-top: -8px; font-size: .87rem; }
    .admin-settings .form-stack { margin-block: 0; }
    .admin-settings .status-note { margin: 0; }
    .admin-settings .button { min-height: 44px; }
    .admin-results { display: grid; gap: 0; }
    .admin-results li { min-height: 44px; padding-block: 10px; border-top: 1px solid var(--line); }
    .admin-actions { display: flex; flex-wrap: wrap; gap: 10px; }
  `,
})
export default class AdminSettingsPage {
  private readonly api = inject(LiveApi);
  readonly settings = signal<AdminSettings | null>(null);
  readonly pending = signal<'save' | 'test' | null>(null);
  readonly result = signal<FinnhubCheck | null>(null);
  readonly error = signal('');
  readonly notice = signal('');
  readonly dateLabel = dateLabel;
  readonly price = formatPrice;

  constructor() {
    void this.load();
  }

  async load(): Promise<void> {
    this.error.set('');
    try {
      this.settings.set(await this.api.request<AdminSettings>('GET', '/api/admin/settings'));
    } catch (error) {
      this.error.set(errorText(error));
    }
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
