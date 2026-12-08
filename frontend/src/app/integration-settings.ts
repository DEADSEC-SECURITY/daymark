import { DatePipe } from '@angular/common';
import { Component, DestroyRef, computed, effect, inject, input, signal } from '@angular/core';
import { ActivatedRoute } from '@angular/router';
import { FormSelect } from './form-select';
import { Icon } from './icon';
import { PreviewStore } from './preview-store';
import { Modal } from './ui';
import { errorText } from './workflow-tools';

type CredentialAccess = 'read' | 'read_write';
interface Credential { id: string; label: string; expiresAt: string; access?: CredentialAccess }
interface IssuedCredential { id: string; key?: string; token?: string; expiresAt: string }

const integrations = {
  api: {title: 'API', name: 'API key', plural: 'API keys', example: 'My script', path: '/api/v1', manage: '/api-keys',
    description: 'Use the read-only API to query accounts, transactions, spending, and bank sync status.'},
  mcp: {title: 'MCP', name: 'MCP bearer token', plural: 'MCP bearer tokens', example: 'Hermes', path: '/mcp', manage: '/mcp-tokens',
    description: 'Connect Hermes or another MCP client to this profile using Streamable HTTP.'},
} as const;

@Component({
  selector: 'daymark-copy-field',
  imports: [Icon],
  template: `
    <label class="copy-field-label" [for]="fieldId()">{{ label() }}</label>
    <div class="copy-field">
      <input #field [id]="fieldId()" [value]="value()" readonly autocomplete="off" spellcheck="false" autocapitalize="off">
      <button type="button" class="button" [attr.aria-label]="'Copy ' + label()" (click)="copy(field)">
        <svg lucideIcon="copy" aria-hidden="true"></svg>{{ copied() ? 'Copied' : 'Copy' }}
      </button>
    </div>
    @if (copyError()) { <p class="secondary" role="status">Text selected. Use your device’s copy shortcut.</p> }
    <span class="sr-only" role="status">{{ copied() ? label() + ' copied.' : '' }}</span>
  `,
})
class CopyField {
  readonly fieldId = input.required<string>();
  readonly label = input.required<string>();
  readonly value = input.required<string>();
  readonly copied = signal(false);
  readonly copyError = signal(false);

  async copy(field: HTMLInputElement): Promise<void> {
    this.copied.set(false);
    this.copyError.set(false);
    try {
      await navigator.clipboard.writeText(this.value());
      this.copied.set(true);
    } catch {
      field.focus();
      field.select();
      this.copyError.set(true);
    }
  }
}

@Component({
  selector: 'daymark-integration-settings',
  imports: [CopyField, DatePipe, FormSelect, Modal],
  template: `
    <section class="panel settings-panel integration-panel" aria-labelledby="integration-heading">
      <header class="integration-intro">
        <h2 id="integration-heading">{{ config.title }}</h2>
        <p class="secondary">{{ config.description }}</p>
      </header>
      <div class="integration-endpoint">
        <daymark-copy-field fieldId="integration-url" [label]="isApi ? 'API base URL' : 'MCP URL'" [value]="endpoint" />
        <p class="secondary">Send <code>Authorization: Bearer &lt;{{ isApi ? 'API key' : 'token' }}&gt;</code> with your requests.</p>
        @if (isApi) { <a class="text-action" href="/api/docs">View API reference</a> }
      </div>
      <h3>{{ config.plural }}</h3>
      @if (store.live) {
        <form class="integration-form" [attr.data-defer-pwa-update]="busy() ? '' : null" (submit)="create($event, label)">
          <label class="form-stack">{{ isApi ? 'Key name' : 'Token name' }}
            <input #label required maxlength="80" [placeholder]="config.example" autocomplete="off" data-pwa-draft>
          </label>
          @if (!isApi) {
            <label class="form-stack"><span id="mcp-token-access-label">Access</span>
              <daymark-select>
                <select #permission aria-labelledby="mcp-token-access-label" [value]="access()" [disabled]="busy()"
                  (change)="access.set(permission.value === 'read_write' ? 'read_write' : 'read')">
                  <option value="read">Read only</option>
                  <option value="read_write">Read and write</option>
                </select>
              </daymark-select>
            </label>
          }
          <button type="submit" class="button primary" [disabled]="busy() || loading()">Create {{ config.name }}</button>
        </form>
        @if (!isApi && access() === 'read_write') {
          <p class="secondary">This token lets the client change records for this profile, including budgets, transactions, and goals.</p>
        }
        @if (issued(); as credential) {
          <div class="integration-issued" data-defer-pwa-update>
            <p class="secondary">Copy this {{ config.name }} now. Daymark displays it once. It expires {{ credential.expiresAt | date:'mediumDate' }}.</p>
            <daymark-copy-field fieldId="issued-credential" [label]="config.name" [value]="credential.secret" />
            <button type="button" class="text-action" (click)="oneTime.set(null)">Hide {{ isApi ? 'key' : 'token' }}</button>
          </div>
        }
        @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
        <p class="change-status" role="status">{{ status() }}</p>
        @if (loading()) { <p class="secondary" role="status">Loading credentials…</p> }
        @else {
          <ul class="rule-list integration-credentials">
            @for (credential of credentials(); track credential.id) {
              <li class="rule-row">
                <div>
                  <strong>{{ credential.label }}</strong>
                  <p class="secondary">@if (!isApi) { {{ credential.access === 'read_write' ? 'Read and write' : 'Read only' }} · }Expires {{ credential.expiresAt | date:'mediumDate' }}</p>
                </div>
                <button class="text-action" type="button" [attr.aria-label]="'Revoke ' + credential.label"
                  [disabled]="busy()" (click)="revoking.set(credential)">Revoke</button>
              </li>
            } @empty {
              @if (!error()) { <li class="secondary">{{ isApi ? 'No API keys yet.' : 'No MCP bearer tokens yet.' }}</li> }
            }
          </ul>
        }
      } @else {
        <p class="secondary">Create credentials in a connected Daymark installation.</p>
      }
    </section>
    @if (revoking(); as credential) {
      <daymark-modal [title]="'Revoke ' + config.name" (dismissed)="revoking.set(null)">
        <p>Clients using <strong>{{ credential.label }}</strong> will lose access immediately.</p>
        <div class="modal-actions">
          <button type="button" class="button" (click)="revoking.set(null)">Cancel</button>
          <button type="button" class="button danger" [disabled]="busy()" (click)="revoke(credential.id)">Revoke</button>
        </div>
      </daymark-modal>
    }
  `,
})
export default class IntegrationSettings {
  readonly store = inject(PreviewStore);
  private readonly destroy = inject(DestroyRef);
  readonly isApi = inject(ActivatedRoute).snapshot.data['integration'] === 'api';
  readonly config = this.isApi ? integrations.api : integrations.mcp;
  readonly endpoint = location.origin + this.config.path;
  readonly credentials = signal<Credential[]>([]);
  readonly access = signal<CredentialAccess>('read');
  readonly oneTime = signal<{id: string; profile: string; secret: string; expiresAt: string} | null>(null);
  readonly issued = computed(() => {
    const credential = this.oneTime();
    return credential?.profile === this.store.activeId() ? credential : null;
  });
  readonly revoking = signal<Credential | null>(null);
  readonly busy = signal(false);
  readonly loading = signal(false);
  readonly error = signal('');
  readonly status = signal('');
  private session = 0;

  constructor() {
    effect(() => {
      const profile = this.store.activeId();
      const session = ++this.session;
      this.credentials.set([]);
      this.access.set('read');
      this.oneTime.set(null);
      this.revoking.set(null);
      this.error.set('');
      this.status.set('');
      this.busy.set(false);
      if (this.store.live && profile && this.store.isOwner()) void this.load(profile, session);
    });
  }

  async create(event: Event, label: HTMLInputElement): Promise<void> {
    event.preventDefault();
    const name = label.value.trim();
    if (!name) { this.error.set('Enter a name for this credential.'); return; }
    await this.change(async (profile, session) => {
      const response = await this.store.api.profile<IssuedCredential>(profile, 'POST', this.config.manage,
        this.isApi ? {label: name} : {label: name, access: this.access()});
      if (!this.current(profile, session)) return;
      const secret = this.isApi ? response.key : response.token;
      if (!secret) throw new Error('The server did not return a credential.');
      this.oneTime.set({id: response.id, profile, secret, expiresAt: response.expiresAt});
      this.status.set(this.config.name + ' created.');
      label.value = '';
      this.access.set('read');
    });
  }

  async revoke(id: string): Promise<void> {
    this.revoking.set(null);
    await this.change(async (profile, session) => {
      await this.store.api.profile(profile, 'DELETE', this.config.manage + '/' + encodeURIComponent(id));
      if (!this.current(profile, session)) return;
      if (this.issued()?.id === id) this.oneTime.set(null);
      this.status.set(this.config.name + ' revoked.');
    });
  }

  private async change(action: (profile: string, session: number) => Promise<void>): Promise<void> {
    const profile = this.store.activeId();
    const session = this.session;
    if (!this.store.live || !profile || !this.store.isOwner() || this.busy() || this.loading()) return;
    this.busy.set(true);
    this.error.set('');
    this.status.set('');
    try {
      await action(profile, session);
      if (this.current(profile, session)) await this.load(profile, session);
    } catch (error) {
      if (this.current(profile, session)) this.error.set(errorText(error));
    } finally {
      if (this.current(profile, session)) this.busy.set(false);
    }
  }

  private async load(profile: string, session: number): Promise<void> {
    this.loading.set(true);
    try {
      const rows = await this.store.api.profile<Credential[]>(profile, 'GET', this.config.manage);
      if (this.current(profile, session)) this.credentials.set(rows);
    } catch (error) {
      if (this.current(profile, session)) this.error.set(errorText(error));
    } finally {
      if (this.current(profile, session)) this.loading.set(false);
    }
  }

  private current(profile: string, session: number): boolean {
    return !this.destroy.destroyed && this.session === session && this.store.activeId() === profile && this.store.isOwner();
  }
}
