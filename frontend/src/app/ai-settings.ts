import { Component, computed, effect, inject, input, output, signal, untracked } from '@angular/core';
import { AiModelSelect, ModelChoice, ModelOptions } from './ai-model-select';
import { FormSwitch } from './form-switch';
import { PreviewStore } from './preview-store';
import { WorkflowResource } from './workflow-tools';

interface AiTask {
  id: string;
  label: string;
  description: string;
  available: boolean;
  enabled: boolean;
  active: boolean;
  useDefault: boolean;
  model: string | null;
  providerId: string | null;
  error: string | null;
}
interface AiSettings extends ModelOptions {
  tasks: AiTask[];
  workerConfigured: boolean;
}
interface AiSelection {
  use_default: boolean;
  enabled: boolean;
  provider_id: string | null;
  model: string | null;
  consent: string | null;
}

@Component({
  selector: 'daymark-ai-task',
  imports: [AiModelSelect, FormSwitch],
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
      @if (!task().useDefault && task().model && !choice()) {
        <p class="status-note">The saved model {{ task().model }} is unavailable. Confirm a replacement to continue.</p>
      } @else if (!task().available) {
        <p class="status-note">An administrator has paused this feature for all profiles.</p>
      } @else if (task().error) {
        <p class="form-error" role="status">{{ task().error }}</p>
      } @else if (task().enabled && !task().active) {
        <p class="status-note">This task is paused. Confirm an available connection to resume.</p>
      }
      @if (options().providers.length) {
        <daymark-ai-model-select [providers]="options().providers" [choice]="choice()" [placeholder]="defaultLabel()"
          [disabled]="saving()" (changed)="choose($event)" />
        @if (!selection() && enabled()) {
          <small>Select a model for this feature or ask an administrator to set the global default.</small>
        }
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
          <button class="button primary" type="button" [disabled]="saving() || (enabled() && (!available() || !provider() || !consented()))"
            (click)="submit(enabled())">Save settings</button>
        </div>
      }
    </section>
  `,
})
class AiTaskCard {
  readonly task = input.required<AiTask>();
  readonly options = input.required<ModelOptions>();
  readonly worker = input.required<boolean>();
  readonly saving = input.required<boolean>();
  readonly changed = output<AiSelection>();
  readonly enabled = signal(false);
  readonly choice = signal<ModelChoice | null>(null);
  readonly consented = signal(false);
  readonly available = computed(() => this.task().available && (this.task().id === 'assistant' || this.worker()) && this.options().providers.length > 0);
  readonly selection = computed(() => this.choice() ?? this.options().defaultModel);
  readonly provider = computed(() => this.options().providers.find(item => item.id === this.selection()?.providerId));
  readonly defaultLabel = computed(() => {
    const selected = this.options().defaultModel;
    const provider = this.options().providers.find(item => item.id === selected?.providerId);
    return selected && provider ? `Global default · ${provider.name} · ${selected.model}` : 'Global default · Not configured';
  });

  constructor() {
    effect(() => {
      const task = this.task();
      const existing = this.options().providers.find(item => item.id === task.providerId);
      const valid = existing && task.model && existing.models.includes(task.model);
      this.enabled.set(task.enabled);
      this.choice.set(valid ? {providerId: existing.id, model: task.model!} : null);
      this.consented.set(task.active);
    });
  }

  choose(choice: ModelChoice | null): void {
    const previous = this.provider();
    this.choice.set(choice);
    if (previous !== this.provider()) this.consented.set(false);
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
      enabled, use_default: !this.choice(),
      provider_id: this.choice()?.providerId ?? null, model: this.choice()?.model ?? null,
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
          <daymark-ai-task [task]="task" [options]="data" [worker]="data.workerConfigured"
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
