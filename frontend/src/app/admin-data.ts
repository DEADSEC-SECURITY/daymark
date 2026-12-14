import { Injectable, inject, signal } from '@angular/core';
import { LiveApi } from './live-api';
import { errorText } from './workflow-tools';

export type KeySource = 'daymark' | 'server' | null;
export type EmailSecurity = 'starttls' | 'tls' | 'none';

export interface AdminEmail {
  source: 'daymark' | 'server' | 'brevo' | null;
  host: string | null;
  port: number | null;
  username: string | null;
  sender: string | null;
  security: EmailSecurity | null;
  hasPassword: boolean;
  workerAvailable: boolean;
}

export interface VehicleFlags {
  vinLookup: boolean;
  plateLookup: boolean;
  estimates: boolean;
}

interface AdminVehicles extends VehicleFlags {
  settingsSource: 'daymark' | 'server';
  keySource: KeySource;
  calls30d: number;
  lastUsedAt: string | null;
}

export interface AdminSettings {
  finnhubSource: KeySource;
  authentikAdminUrl: string | null;
  localEnabled: boolean;
  localSession: boolean;
  email: AdminEmail;
  vehicles: AdminVehicles;
  integrations: {
    braveSource?: KeySource;
    assetPrices?: Record<string, KeySource>;
    plaid: { environment: string; clientIdSource: KeySource; secretSource: KeySource };
    email: { keySource: KeySource; senderEmail: string | null; senderSource: KeySource };
    sso: { secretSource: KeySource; environmentOnly: boolean } | null;
  };
}

// Installation settings shared by the Admin sections. The Admin page provides one instance and loads it.
@Injectable()
export class AdminData {
  private readonly api = inject(LiveApi);
  readonly settings = signal<AdminSettings | null>(null);
  readonly error = signal('');

  async load(): Promise<void> {
    this.error.set('');
    try {
      this.settings.set(await this.api.request<AdminSettings>('GET', '/api/admin/settings'));
    } catch (error) {
      this.error.set(errorText(error));
    }
  }
}
