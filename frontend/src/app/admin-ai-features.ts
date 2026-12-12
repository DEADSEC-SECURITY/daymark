import { Component, inject, signal, viewChild } from '@angular/core';
import { FormSwitch } from './form-switch';
import { LiveApi } from './live-api';
import { PreviewStore } from './preview-store';
import { errorText } from './workflow-tools';
import { AiModelSelect, ModelChoice, ModelOptions, sameChoice } from './ai-model-select';
import AiSettingsPage from './ai-settings';

interface AiFeature {
  id: string;
  label: string;
  description: string;
  available: boolean;
}

interface FeatureList extends ModelOptions {
  features: AiFeature[];
}

const FEATURE_PATH = '/api/admin/ai/features';

@Component({
  selector: 'daymark-admin-ai-features',
  imports: [AiSettingsPage, AiModelSelect, FormSwitch],
  styleUrls: ['./admin-settings.css', './ai-settings.css'],
  template: `
    <div class="settings-stack">
      @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
      @if (status()) { <p class="status-note" role="status">{{ status() }}</p> }
      @if (loading()) { <p class="secondary" role="status">Loading AI features…</p> }
      @if (settings(); as data) {
        <section class="panel settings-card admin-card" aria-labelledby="ai-default-title">
          <header class="admin-intro">
            <h2 id="ai-default-title">Global default</h2>
            <p class="secondary">Applies to all profiles. Each feature can use a different model. Switching providers requires fresh approval.</p>
          </header>
          @if (data.defaultUnavailable) {
            <p class="status-note">The saved default is unavailable. Features using it are paused.</p>
          }
          @if (data.providers.length) {
            <div class="ai-default-row">
              <daymark-ai-model-select [providers]="data.providers" [choice]="choice()" placeholder="No global default"
                [disabled]="saving()" (changed)="choice.set($event)" />
              <button class="button primary" type="button" (click)="saveDefault()"
                [disabled]="saving() || (!data.defaultUnavailable && sameChoice(data.defaultModel, choice()))">Save default</button>
            </div>
            @if (data.defaultModel && !choice()) {
              <small>Removing the default pauses features that use it.</small>
            }
          } @else {
            <p class="secondary">Connect a provider in Admin → AI providers to choose a default.</p>
          }
        </section>
      }
      <section class="panel settings-card admin-card" aria-labelledby="ai-availability">
        <header class="admin-intro">
          <h2 id="ai-availability">Feature availability</h2>
          <p class="secondary">Allow or pause each feature for all profiles. Each profile owner still opts in.</p>
        </header>
        @if (settings()?.features; as options) {
          <div>
            @for (feature of options; track feature.id) {
              <div class="settings-row settings-toggle">
                <span>
                  <strong [id]="'availability-' + feature.id">{{ feature.label }}</strong>
                  <small>{{ feature.description }}</small>
                </span>
                <button daymarkSwitch [checked]="feature.available" [disabled]="saving()"
                  [attr.aria-labelledby]="'availability-' + feature.id" (click)="toggle(feature)"></button>
              </div>
            }
          </div>
        } @else if (error()) {
          <div class="admin-actions"><button class="button" type="button" (click)="load()">Try again</button></div>
        }
      </section>
      @if (store.isOwner()) {
        <section class="settings-stack" aria-labelledby="ai-current-profile">
          <div>
            <h2 id="ai-current-profile">Profile settings</h2>
            <p class="secondary">{{ store.profile().name }}</p>
          </div>
          <daymark-ai-settings />
        </section>
      } @else {
        <p class="status-note">Select a profile you own to manage its AI settings here.</p>
      }
    </div>
  `,
})
export default class AdminAiFeatures {
  private readonly api = inject(LiveApi);
  private readonly profileSettings = viewChild(AiSettingsPage);
  readonly store = inject(PreviewStore);
  readonly settings = signal<FeatureList | null>(null);
  readonly choice = signal<ModelChoice | null>(null);
  readonly sameChoice = sameChoice;
  readonly loading = signal(false);
  readonly saving = signal(false);
  readonly error = signal('');
  readonly status = signal('');

  constructor() { void this.load(); }

  async load(): Promise<void> {
    this.loading.set(true);
    this.error.set('');
    try {
      const data = await this.api.request<FeatureList>('GET', FEATURE_PATH);
      this.settings.set(data);
      this.choice.set(data.defaultModel);
    } catch (error) {
      this.error.set(errorText(error));
    } finally {
      this.loading.set(false);
    }
  }

  toggle(feature: AiFeature): Promise<void> {
    const available = !feature.available;
    return this.update(FEATURE_PATH + '/' + encodeURIComponent(feature.id), {available},
      available ? `${feature.label} is available to profiles.` : `${feature.label} is paused for all profiles.`);
  }

  saveDefault(): Promise<void> {
    const choice = this.choice();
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
      const data = await this.api.request<FeatureList>('PUT', path, body);
      this.settings.set(data);
      if (path === '/api/admin/ai/default-model') this.choice.set(data.defaultModel);
      const profile = this.profileSettings()?.resource;
      profile?.status.set('');
      await profile?.load();
      this.status.set(message);
    } catch (error) {
      this.error.set(errorText(error));
    } finally {
      this.saving.set(false);
    }
  }
}
