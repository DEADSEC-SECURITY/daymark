import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { FormSelect } from './form-select';
import { FormSwitch } from './form-switch';
import { PreviewStore } from './preview-store';
import { WorkflowResource } from './workflow-tools';

interface TaskProvider {
  id: string;
  name: string;
  endpoint: string;
  models: string[];
  consent: string;
}
interface AiTask {
  id: string;
  label: string;
  description: string;
  available: boolean;
  enabled: boolean;
  active: boolean;
  model: string | null;
  providerId: string | null;
  error: string | null;
}
interface AiSettings {
  providers: TaskProvider[];
  tasks: AiTask[];
  workerConfigured: boolean;
}
interface AiSelection {
  enabled: boolean;
  provider_id: string | null;
  model: string | null;
  consent: string | null;
}

@Component({
  selector: 'daymark-ai-task',
  imports: [FormSelect, FormSwitch],
  styleUrl: './ai-settings.css',
  template: `
    <section class="panel settings-card ai-task" [attr.aria-labelledby]="task().id + '-title'">
      <header class="settings-row settings-toggle">
        <div>
          <h2 [id]="task().id + '-title'">{{ task().label }}</h2>
          <p class="secondary">{{ task().description }}</p>
        </div>
        <button daymarkSwitch [checked]="enabled()" [disabled]="saving() || (!available() && !task().enabled)"
          [attr.aria-labelledby]="task().id + '-title'" (click)="toggle()"></button>
      </header>
      @if (!task().available) {
        <p class="status-note">An administrator has paused this feature for all profiles.</p>
      } @else if (task().error) {
        <p class="form-error" role="status">{{ task().error }}</p>
      } @else if (task().enabled && !task().active) {
        <p class="status-note">This task is paused. Confirm an available connection to resume.</p>
      }
      @if (providers().length) {
        <div class="ai-controls">
          <label class="workflow-field">Provider
            <daymark-select><select [disabled]="saving()" (change)="chooseProvider($any($event.target).value)">
              <option value="" [selected]="!providerId()">Choose provider</option>
              @for (item of providers(); track item.id) { <option [value]="item.id" [selected]="item.id === providerId()">{{ item.name }}</option> }
            </select></daymark-select>
          </label>
          <label class="workflow-field">Model
            <daymark-select><select [disabled]="saving() || !provider()" (change)="model.set($any($event.target).value)">
              <option value="" [selected]="!model()">Choose model</option>
              @for (id of provider()?.models ?? []; track id) { <option [value]="id" [selected]="id === model()">{{ id }}</option> }
            </select></daymark-select>
          </label>
        </div>
        @if (enabled() && provider(); as destination) {
          <label class="check-line ai-consent">
            <input type="checkbox" [checked]="consented()" [disabled]="saving()" (change)="consented.set($any($event.target).checked)">
            <span>
              @if (task().id === 'assistant') {
                Allow Daymark to send chat messages and relevant financial data, including balances, holdings and transactions,
                to <strong>{{ destination.name }}</strong>. Web searches use a separate query you enter.
              } @else {
                Allow this task to send minimized transaction text and category names to <strong>{{ destination.name }}</strong>.
              }
              <small>{{ destination.endpoint }}</small></span>
          </label>
        }
        <div class="inline-actions">
          <button class="button primary" type="button" [disabled]="saving() || (enabled() && (!available() || !provider() || !model() || !consented()))"
            (click)="submit(enabled())">Save settings</button>
        </div>
      }
    </section>
  `,
})
class AiTaskCard {
  readonly task = input.required<AiTask>();
  readonly providers = input.required<TaskProvider[]>();
  readonly worker = input.required<boolean>();
  readonly saving = input.required<boolean>();
  readonly changed = output<AiSelection>();
  readonly enabled = signal(false);
  readonly providerId = signal('');
  readonly model = signal('');
  readonly consented = signal(false);
  readonly available = computed(() => this.task().available && (this.task().id === 'assistant' || this.worker()) && this.providers().length > 0);
  readonly provider = computed(() => this.providers().find(item => item.id === this.providerId()));

  constructor() {
    effect(() => {
      const task = this.task();
      const existing = this.providers().find(item => item.id === task.providerId);
      this.enabled.set(task.enabled);
      this.providerId.set(existing?.id ?? '');
      this.model.set(existing?.models.includes(task.model ?? '') ? task.model! : '');
      this.consented.set(task.active);
    });
  }

  chooseProvider(id: string): void {
    this.providerId.set(id);
    this.model.set(this.provider()?.models[0] ?? '');
    this.consented.set(false);
  }

  toggle(): void {
    if (this.enabled() && this.task().enabled) {
      this.submit(false);
    } else {
      this.enabled.update(value => !value);
    }
  }

  submit(enabled: boolean): void {
    this.changed.emit({
      enabled, provider_id: this.providerId() || null, model: this.model() || null,
      consent: enabled && this.consented() ? this.provider()?.consent ?? null : null,
    });
  }
}

@Component({
  selector: 'daymark-ai-settings',
  imports: [AiTaskCard],
  template: `
    <div class="settings-stack">
      @if (resource.error()) { <p class="form-error" role="alert">{{ resource.error() }}</p> }
      @if (resource.status()) { <p class="status-note" role="status">{{ resource.status() }}</p> }
      @if (resource.loading()) { <p class="secondary" role="status">Loading AI settings…</p> }
      @if (resource.data(); as data) {
        @if (!data.providers.length) { <p class="status-note">An administrator can add a model in Admin → AI providers.</p> }
        @if (!data.workerConfigured) { <p class="status-note">AI suggestions require the Daymark background worker.</p> }
        @for (task of data.tasks; track task.id) {
          <daymark-ai-task [task]="task" [providers]="data.providers" [worker]="data.workerConfigured"
            [saving]="resource.saving()" (changed)="save(task.id, $event)" />
        }
      }
    </div>
  `,
})
export default class AiSettingsPage {
  readonly store = inject(PreviewStore);
  readonly resource = new WorkflowResource<AiSettings>(this.store, () => '/ai');

  constructor() {
    effect(() => {
      if (this.store.activeId() && this.store.isOwner()) {
        this.resource.status.set('');
        untracked(() => void this.resource.load());
      }
    });
  }

  save(task: string, selection: AiSelection): void {
    void this.resource.save('PUT', '/ai/' + encodeURIComponent(task), selection,
      selection.enabled ? 'AI task settings saved.' : 'AI task is off.');
  }
}
