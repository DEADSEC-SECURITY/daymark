import { Component, inject, signal, viewChild } from '@angular/core';
import { FormSwitch } from './form-switch';
import { LiveApi } from './live-api';
import { PreviewStore } from './preview-store';
import { errorText } from './workflow-tools';
import AiSettingsPage from './ai-settings';

interface AiFeature {
  id: string;
  label: string;
  description: string;
  available: boolean;
}

interface FeatureList {
  features: AiFeature[];
}

const FEATURE_PATH = '/api/admin/ai/features';

@Component({
  selector: 'daymark-admin-ai-features',
  imports: [AiSettingsPage, FormSwitch],
  styleUrl: './admin-settings.css',
  template: `
    <div class="settings-stack">
      <section class="panel settings-card admin-card" aria-labelledby="ai-availability">
        <header class="admin-intro">
          <h2 id="ai-availability">Feature availability</h2>
          <p class="secondary">Allow or pause each feature for all profiles. Each profile owner still chooses a model and opts in.</p>
        </header>
        @if (error()) { <p class="form-error" role="alert">{{ error() }}</p> }
        @if (status()) { <p class="status-note" role="status">{{ status() }}</p> }
        @if (loading()) { <p class="secondary" role="status">Loading AI features…</p> }
        @if (features(); as options) {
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
  readonly features = signal<AiFeature[] | null>(null);
  readonly loading = signal(false);
  readonly saving = signal(false);
  readonly error = signal('');
  readonly status = signal('');

  constructor() { void this.load(); }

  async load(): Promise<void> {
    this.loading.set(true);
    this.error.set('');
    try {
      this.features.set((await this.api.request<FeatureList>('GET', FEATURE_PATH)).features);
    } catch (error) {
      this.error.set(errorText(error));
    } finally {
      this.loading.set(false);
    }
  }

  async toggle(feature: AiFeature): Promise<void> {
    if (this.saving()) return;
    this.saving.set(true);
    this.error.set('');
    this.status.set('');
    try {
      const available = !feature.available;
      const result = await this.api.request<FeatureList>('PUT', FEATURE_PATH + '/' + encodeURIComponent(feature.id), {available});
      this.features.set(result.features);
      const profile = this.profileSettings()?.resource;
      profile?.status.set('');
      await profile?.load();
      this.status.set(available ? `${feature.label} is available to profiles.` : `${feature.label} is paused for all profiles.`);
    } catch (error) {
      this.error.set(errorText(error));
    } finally {
      this.saving.set(false);
    }
  }
}
