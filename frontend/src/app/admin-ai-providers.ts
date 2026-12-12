import { Component, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { FormsModule } from '@angular/forms';
import { FormSelect } from './form-select';
import { Icon } from './icon';
import { LiveApi } from './live-api';
import { errorText } from './workflow-tools';

type ProviderKind = 'openai' | 'anthropic' | 'compatible';

interface ProviderConnection {
  id: string;
  name: string;
  kind: ProviderKind;
  endpoint: string;
  models: string[];
  source: 'daymark' | 'server';
  hasKey: boolean;
  available: boolean;
}

interface ProviderList {
  providers: ProviderConnection[];
  compatibleOrigins: string[];
}

const PROVIDERS_PATH = '/api/admin/ai/providers';

@Component({
  selector: 'daymark-admin-ai-providers',
  imports: [FormSelect, FormsModule, Icon, RouterLink],
  styleUrls: ['./admin-settings.css', './ai-settings.css'],
  template: `
    <section class="panel settings-card admin-card" aria-labelledby="provider-title">
      <header class="ai-header">
        <div class="admin-intro">
          <h2 id="provider-title">AI providers</h2>
          <p class="secondary">Daymark loads models when you connect a provider. Choose a default in <a class="text-action" routerLink="/admin/ai-features">AI features</a>.</p>
        </div>
        <button class="button primary" type="button" [disabled]="busy() || editing()" (click)="edit()">
          <svg lucideIcon="plus"></svg> Add provider
        </button>
      </header>
      @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
      @if (status()) { <p class="status-note" role="status">{{ status() }}</p> }
      @if (loading()) { <p class="secondary" role="status">Loading AI providers…</p> }
      @if (editing()) {
        <form class="ai-provider-form admin-key" data-defer-pwa-update (ngSubmit)="save()">
          <h3>{{ selected() ? 'Edit provider' : 'New provider' }}</h3>
          <div class="admin-fields">
            <label class="workflow-field">Provider type
              <daymark-select>
                <select [(ngModel)]="kind" name="kind" [disabled]="!!selected() || busy()" (ngModelChange)="changeKind($event)">
                  <option value="openai">OpenAI</option>
                  <option value="anthropic">Anthropic Claude</option>
                  <option value="compatible">OpenAI-compatible</option>
                </select>
              </daymark-select>
            </label>
            <label class="workflow-field">Connection name
              <input [(ngModel)]="name" name="name" maxlength="80" required [disabled]="busy()">
            </label>
            @if (kind === 'compatible') {
              <label class="workflow-field admin-wide">Base URL
                <input [(ngModel)]="endpoint" name="endpoint" type="url" required maxlength="500"
                  [disabled]="busy()" placeholder="http://ollama:11434/v1" autocomplete="off"
                  autocapitalize="none" spellcheck="false">
                @if (data()?.compatibleOrigins?.length) {
                  <small>Allowed origins {{ data()?.compatibleOrigins?.join(', ') }}</small>
                } @else {
                  <small>Allow the server origin with <code>DAYMARK_AI_COMPATIBLE_ORIGINS</code> before connecting it.</small>
                }
              </label>
            }
            <label class="workflow-field admin-wide">API key
              <input [(ngModel)]="key" name="key" type="password" maxlength="1024" autocomplete="new-password"
                [required]="kind !== 'compatible' && !selected()?.hasKey" [disabled]="busy()"
                [placeholder]="selected()?.hasKey ? 'Leave blank to keep the saved key' : kind === 'compatible' ? 'Optional' : 'Provider API key'">
            </label>
            @if (kind === 'compatible' && selected()?.hasKey) {
              <label class="check-line admin-wide">
                <input [(ngModel)]="clearKey" name="clear-key" type="checkbox" [disabled]="busy() || !!key"> Clear saved API key
              </label>
            }
            <details class="admin-wide ai-manual">
              <summary>Advanced model settings</summary>
              <label class="workflow-field">Model IDs (optional)
                <textarea [(ngModel)]="modelText" name="models" rows="3" maxlength="165000" [disabled]="busy()"
                  placeholder="Load automatically" autocomplete="off" autocapitalize="none" spellcheck="false"></textarea>
                <small>Leave blank to discover models, or enter one ID per line to limit the list or use a provider without model discovery.</small>
              </label>
            </details>
          </div>
          <div class="admin-actions">
            <button class="button primary" type="submit" [disabled]="busy()">{{ busy() ? (modelText.trim() ? 'Saving…' : 'Loading models…') : 'Save provider' }}</button>
            <button class="button" type="button" [disabled]="busy()" (click)="close()">Cancel</button>
          </div>
        </form>
      }
      @if (data(); as catalog) {
        <ul class="admin-keys ai-provider-list">
          @for (provider of catalog.providers; track provider.id) {
            <li>
              <div class="ai-provider-heading">
                <div class="key-text">
                  <h3>{{ provider.name }}</h3>
                  <p class="secondary">{{ kindLabel(provider.kind) }} · {{ provider.source === 'server' ? 'Server environment' : 'Saved in Daymark' }}</p>
                  <code>{{ provider.endpoint }}</code>
                  @if (provider.available) {
                    <small>{{ provider.models.length }} {{ provider.models.length === 1 ? 'model' : 'models' }} · Test structured JSON support before use.</small>
                  }
                  @if (!provider.available) { <small role="status">Update this connection to make it available.</small> }
                </div>
                <div class="admin-actions">
                  @if (provider.source === 'daymark' && provider.available) {
                    <button class="button" type="button" [disabled]="busy() || editing()" (click)="refresh(provider)">
                      {{ refreshing() === provider.id ? 'Loading models…' : 'Refresh models' }}
                    </button>
                  }
                  <button class="button" type="button" [disabled]="busy() || editing()" (click)="edit(provider)">Edit</button>
                  @if (provider.source === 'daymark') {
                    <button class="icon-button" type="button" [attr.aria-label]="'Remove ' + provider.name"
                      [disabled]="busy() || editing()" (click)="removeTarget.set(provider.id)"><svg lucideIcon="delete"></svg></button>
                  }
                </div>
              </div>
              @if (removeTarget() === provider.id) {
                <div class="admin-actions">
                  <span class="secondary">Remove this saved provider?</span>
                  <button class="button" type="button" [disabled]="busy()" (click)="remove(provider)">Remove</button>
                  <button class="text-action" type="button" (click)="removeTarget.set(null)">Cancel</button>
                </div>
              } @else {
                <div class="ai-provider-test">
                  <label class="workflow-field">Model to test
                    <daymark-select>
                      <select #model [disabled]="busy() || !provider.available" [attr.aria-label]="'Model to test for ' + provider.name">
                        @for (id of provider.models; track id) { <option [value]="id">{{ id }}</option> }
                      </select>
                    </daymark-select>
                  </label>
                  <button class="button" type="button" [disabled]="busy() || !provider.available" (click)="test(provider, model.value)">Test model</button>
                </div>
              }
            </li>
          } @empty {
            @if (!editing()) { <li class="empty">Add a provider to make its models available in Settings.</li> }
          }
        </ul>
      }
    </section>
  `,
})
export default class AdminAiProviders {
  private readonly api = inject(LiveApi);
  readonly data = signal<ProviderList | null>(null);
  readonly editing = signal(false);
  readonly selected = signal<ProviderConnection | null>(null);
  readonly removeTarget = signal<string | null>(null);
  readonly status = signal('');
  readonly error = signal('');
  readonly refreshing = signal('');
  readonly busy = signal(false);
  readonly loading = signal(false);
  kind: ProviderKind = 'openai';
  name = '';
  endpoint = '';
  key = '';
  clearKey = false;
  modelText = '';

  constructor() { void this.load(); }

  kindLabel(kind: ProviderKind): string {
    return {openai: 'OpenAI', anthropic: 'Anthropic Claude', compatible: 'OpenAI-compatible'}[kind];
  }

  changeKind(kind: ProviderKind): void {
    this.kind = kind;
    this.name = this.kindLabel(kind);
    this.key = '';
    this.modelText = '';
  }

  private async load(): Promise<void> {
    this.loading.set(true);
    try {
      this.data.set(await this.api.request<ProviderList>('GET', PROVIDERS_PATH));
    } catch (error) {
      this.error.set(errorText(error));
    } finally {
      this.loading.set(false);
    }
  }

  edit(provider?: ProviderConnection): void {
    this.selected.set(provider ?? null);
    this.kind = provider?.kind ?? 'openai';
    this.name = provider?.name ?? this.kindLabel(this.kind);
    this.endpoint = provider?.endpoint ?? '';
    this.modelText = provider?.models.join('\n') ?? '';
    this.key = '';
    this.clearKey = false;
    this.removeTarget.set(null);
    this.error.set('');
    this.status.set('');
    this.editing.set(true);
  }

  close(): void {
    this.key = '';
    this.editing.set(false);
    this.selected.set(null);
  }

  async save(): Promise<void> {
    const provider = this.selected();
    const models = [...new Set(this.modelText.split(/\r?\n/).map(value => value.trim()).filter(Boolean))];
    await this.perform(async () => {
      this.data.set(await this.api.request<ProviderList>(provider ? 'PUT' : 'POST',
        provider ? this.path(provider) : PROVIDERS_PATH, {
          kind: this.kind, name: this.name, models,
          endpoint: this.kind === 'compatible' ? this.endpoint.trim() : null,
          api_key: this.key.trim() || (this.clearKey ? '' : null),
        }));
      this.close();
    }, 'Provider saved.');
  }

  async refresh(provider: ProviderConnection): Promise<void> {
    this.refreshing.set(provider.id);
    await this.perform(async () => {
      this.data.set(await this.api.request<ProviderList>('POST', this.path(provider) + '/refresh'));
    }, 'Model list refreshed.');
    this.refreshing.set('');
  }

  remove(provider: ProviderConnection): Promise<void> {
    return this.perform(async () => {
      this.data.set(await this.api.request<ProviderList>('DELETE', this.path(provider)));
      this.removeTarget.set(null);
    }, 'Saved connection removed.');
  }

  test(provider: ProviderConnection, model: string): Promise<void> {
    return this.perform(async () => {
      await this.api.request('POST', this.path(provider) + '/test', {model});
    }, `${model} returned valid JSON for the test transaction.`);
  }

  private path(provider: ProviderConnection): string {
    return PROVIDERS_PATH + '/' + encodeURIComponent(provider.id);
  }

  private async perform(operation: () => Promise<void>, message: string): Promise<void> {
    if (this.busy()) return;
    this.busy.set(true);
    this.error.set('');
    this.status.set('');
    try {
      await operation();
      this.status.set(message);
    } catch (error) {
      this.error.set(errorText(error));
    } finally {
      this.busy.set(false);
    }
  }
}
