import { Injectable, signal } from '@angular/core';
import { liveMode } from './environment';
import type { Account, Category, Rule, Transaction } from './finance';

export interface Person { id: string; name: string; }
export interface ProfileEntry extends Person { owner: boolean; }
export interface Session { user: Person; profiles: ProfileEntry[]; csrfToken: string; plaidEnvironment: string; plaidConfigured: boolean; }
export interface BankStatus {
  institution: string;
  environment: string;
  status: string;
  lastImportAt: string | null;
  sourceUpdatedAt: string | null;
  errorCode: string | null;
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
  readonly session = signal<Session | null>(null);
  readonly unavailable = signal(false);
  private csrf = '';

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

  async request<T>(method: string, url: string, body?: unknown, allowAnonymous = false): Promise<T> {
    const response = await fetch(url, {
      method, credentials: 'same-origin', redirect: 'error', cache: 'no-store',
      headers: { Accept: 'application/json', ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
        ...(method === 'GET' ? {} : { 'X-Daymark-CSRF': this.csrf }) },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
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
    if (response.status === 204) return undefined as T;
    return response.json();
  }

  profile<T>(id: string, method: string, path: string, body?: unknown): Promise<T> {
    return this.request<T>(method, '/api/profiles/' + encodeURIComponent(id) + path, body);
  }
}
