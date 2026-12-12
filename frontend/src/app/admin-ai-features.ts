import { Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { FormSwitch } from './form-switch';
import { LiveApi } from './live-api';
import { errorText } from './workflow-tools';
import { AiModelSelect, ModelChoice, ModelOptions } from './ai-model-select';

interface AiFeature {
  id: string;
  label: string;
  description: string;
  enabled: boolean;
  active: boolean;
  providerId: string | null;
  model: string | null;
  error: string | null;
}

interface FeatureList extends ModelOptions {
  features: AiFeature[];
  workerConfigured: boolean;
}

const FEATURE_PATH = '/api/admin/ai/features';

@Component({
  selector: 'daymark-admin-ai-features',
  imports: [AiModelSelect, FormSwitch, RouterLink],
  styleUrls: ['./admin-settings.css', './ai-settings.css'],
  template: `
    <div class="settings-stack">
      @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
      @if (settings(); as data) {
        <section class="panel settings-card admin-card" aria-labelledby="ai-default-title">
          <header class="admin-intro">
            <h2 id="ai-default-title">Global default</h2>
            <p class="secondary">Applies to all profiles. Choose a different model for any feature below.</p>
          </header>
          @if (data.defaultUnavailable) {
            <p class="status-note">The default model is unavailable. Select a replacement to resume features that use it.</p>
          }
          @if (data.providers.length) {
            <daymark-ai-model-select [providers]="data.providers" [choice]="data.defaultModel"
              label="Default model" placeholder="No global default" [disabled]="saving()" (changed)="saveDefault($event)" />
          } @else {
            <p class="status-note">Connect a provider in <a class="text-action" routerLink="/admin/ai-providers">AI providers</a> to get started.</p>
          }
        </section>
        <section class="panel settings-card admin-card" aria-labelledby="ai-features-title">
          <header class="admin-intro">
            <h2 id="ai-features-title">AI features</h2>
            <p class="secondary">Changes save automatically for everyone. Each profile’s data stays separate.</p>
          </header>
          <ul class="admin-keys">
            @for (feature of features(); track feature.id) {
              @let selection = feature.selection;
              @let needsWorker = feature.id === 'transaction-categorization' && !data.workerConfigured;
              <li class="ai-task">
                <div class="key-text">
                  <h3 [id]="'ai-feature-' + feature.id">{{ feature.label }}</h3>
                  <p class="secondary">{{ feature.description }}</p>
                  @if (needsWorker) {
                    <small>Configure the Daymark background worker to enable suggestions.</small>
                  } @else if (feature.error) {
                    <small role="status">{{ feature.error }}</small>
                  } @else if (feature.enabled && !feature.active) {
                    <small>Paused. Select an available model or restore the connection.</small>
                  } @else if (!selection && !data.defaultModel && data.providers.length) {
                    <small>Choose a model before enabling this feature.</small>
                  }
                </div>
                <daymark-ai-model-select [providers]="data.providers" [choice]="selection"
                  [label]="feature.label + ' model'" [hideLabel]="true" [placeholder]="defaultLabel(data)"
                  [disabled]="saving() || !data.providers.length" (changed)="saveFeature(feature, feature.enabled, $event)" />
                <button daymarkSwitch [checked]="feature.enabled"
                  [disabled]="saving() || (!feature.enabled && (needsWorker || !hasModel(data, selection)))"
                  [attr.aria-labelledby]="'ai-feature-' + feature.id" (click)="saveFeature(feature, !feature.enabled)"></button>
              </li>
            }
          </ul>
          <small role="status">{{ saving() ? 'Saving…' : status() }}</small>
        </section>
      } @else if (error()) {
        <div class="admin-actions"><button class="button" type="button" (click)="load()">Try again</button></div>
      } @else {
        <p class="secondary" role="status">Loading AI features…</p>
      }
    </div>
  `,
})
export default class AdminAiFeatures {
  private readonly api = inject(LiveApi);
  readonly settings = signal<FeatureList | null>(null);
  readonly saving = signal(false);
  readonly error = signal('');
  readonly status = signal('');

  constructor() { void this.load(); }

  async load(): Promise<void> {
    this.error.set('');
    try {
      this.settings.set(await this.api.request<FeatureList>('GET', FEATURE_PATH));
    } catch (error) {
      this.error.set(errorText(error));
    }
  }

  // Keep the select value stable between saves. NgModel schedules a render for every new object.
  readonly features = computed(() => this.settings()?.features.map(feature => ({
    ...feature,
    selection: feature.providerId && feature.model ? {providerId: feature.providerId, model: feature.model} : null,
  })) ?? []);

  hasModel(data: FeatureList, choice: ModelChoice | null): boolean {
    return choice ? data.providers.some(p => p.id === choice.providerId && p.models.includes(choice.model)) : !!data.defaultModel;
  }

  defaultLabel(data: FeatureList): string {
    const selected = data.defaultModel;
    const provider = data.providers.find(p => p.id === selected?.providerId);
    return selected && provider ? `Global default · ${provider.name} · ${selected.model}` : 'Global default · Not configured';
  }

  saveFeature(feature: AiFeature, enabled: boolean, choice?: ModelChoice | null): Promise<void> {
    const body = choice === undefined ? {enabled} : {
      enabled, provider_id: choice?.providerId ?? null, model: choice?.model ?? null,
    };
    return this.update(FEATURE_PATH + '/' + encodeURIComponent(feature.id), body, feature.label + ' updated.');
  }

  saveDefault(choice: ModelChoice | null): Promise<void> {
    return this.update('/api/admin/ai/default-model', {
      provider_id: choice?.providerId ?? null, model: choice?.model ?? null,
    }, choice ? 'Global default saved.' : 'Global default removed.');
  }

  private async update(path: string, body: object, message: string): Promise<void> {
    if (this.saving()) return;
    this.saving.set(true);
    this.error.set('');
    this.status.set('');
    try {
      this.settings.set(await this.api.request<FeatureList>('PUT', path, body));
      this.status.set(message);
    } catch (error) {
      this.error.set(errorText(error));
    } finally {
      this.saving.set(false);
    }
  }
}
