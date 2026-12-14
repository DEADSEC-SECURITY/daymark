import { DestroyRef, Injectable, inject, signal } from '@angular/core';
import { liveMode } from './environment';
import type { Account, Category, Rule, Transaction } from './finance';

export interface Person { id: string; name: string; canEdit?: boolean; }
export interface ProfileEntry extends Person { owner: boolean; }
export interface CurrencyDisplay { currency: string; enabled: boolean; supported: string[]; }
export interface Session { local?: boolean; emailVerified?: boolean; currencyDisplay?: CurrencyDisplay; user: Person; admin?: boolean; profiles: ProfileEntry[]; csrfToken: string; plaidEnvironment: string; plaidConfigured: boolean; }
export interface BankStatus {
  id: string;
  institution: string;
  environment: string;
  status: string;
  lastImportAt: string | null;
  sourceUpdatedAt: string | null;
  errorCode: string | null;
  country?: string | null;
  consentExpiresAt?: string | null;
}
export interface Snapshot extends ProfileEntry {
  accounts: Account[];
  transactions: (Omit<Transaction, 'icon'> & {categoryReason?: string})[];
  categories: Category[];
  rules: Rule[];
  viewers: Person[];
  connections: BankStatus[];
}

@Injectable({ providedIn: 'root' })
export class LiveApi {
  readonly enabled = liveMode;
  readonly assistantRevision = signal(0);
  readonly session = signal<Session | null>(null);
  readonly unavailable = signal(false);
  readonly online = signal(navigator.onLine);
  private csrf = '';

  constructor() {
    if (!this.enabled) return;
    const connected = () => this.online.set(true);
    const disconnected = () => this.online.set(false);
    window.addEventListener('online', connected);
    window.addEventListener('offline', disconnected);
    inject(DestroyRef).onDestroy(() => {
      window.removeEventListener('online', connected);
      window.removeEventListener('offline', disconnected);
    });
  }

  async initialize(): Promise<void> {
    if (!this.enabled) return;
    try {
      const session = await this.request<Session>('GET', '/api/session', undefined, true);
      this.session.set(session);
      this.csrf = session?.csrfToken ?? '';
    } catch {
      this.unavailable.set(true);
    }
  }

  async request<T>(method: string, url: string, body?: unknown, allowAnonymous = false,
                   headers: Record<string, string> = {}): Promise<T> {
    if (!this.online()) throw new Error('Connect to the internet to access your financial data.');
    const contentType = body instanceof Blob ? body.type : 'application/json';
    const response = await fetch(url, {
      method, credentials: 'same-origin', redirect: 'error', cache: 'no-store',
      headers: { Accept: 'application/json', 'ngsw-bypass': 'true', ...(body === undefined ? {} : { 'Content-Type': contentType }),
        ...(method === 'GET' ? {} : { 'X-Daymark-CSRF': this.csrf }), ...headers },
      ...(body === undefined ? {} : { body: body instanceof Blob ? body : JSON.stringify(body) }),
    });
    if (response.status === 401 && allowAnonymous) return null as T;
    if (response.status === 401) {
      this.session.set(null);
      location.assign('/sign-in');
      throw new Error('Sign in to continue.');
    }
    if (!response.ok) {
      const data = await response.json().catch(() => null);
      throw new Error(typeof data?.detail === 'string' ? data.detail : 'Daymark could not complete the request.');
    }
    if ((method === 'PUT' && (url === '/api/admin/ai/features/assistant' ||
        url === '/api/admin/ai/default-model' || url === '/api/admin/integrations/brave')) ||
        (method !== 'GET' && url.startsWith('/api/admin/ai/providers') && !url.endsWith('/test'))) {
      this.assistantRevision.update(value => value + 1);
    }
    if (response.status === 204) return undefined as T;
    return response.json();
  }

  profile<T>(id: string, method: string, path: string, body?: unknown, headers?: Record<string, string>): Promise<T> {
    return this.request<T>(method, '/api/profiles/' + encodeURIComponent(id) + path, body, false, headers);
  }
}
