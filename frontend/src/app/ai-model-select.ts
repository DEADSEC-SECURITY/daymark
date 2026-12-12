import { Component, input, output } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { FormSelect } from './form-select';

export interface TaskProvider {
  id: string;
  name: string;
  endpoint: string;
  models: string[];
  consent: string;
}
export interface ModelChoice { providerId: string; model: string; }
export interface ModelOptions {
  providers: TaskProvider[];
  defaultModel: ModelChoice | null;
  defaultUnavailable: boolean;
}

export function sameChoice(a: ModelChoice | null, b: ModelChoice | null): boolean {
  return a?.providerId === b?.providerId && a?.model === b?.model;
}

@Component({
  selector: 'daymark-ai-model-select',
  imports: [FormSelect, FormsModule],
  styles: [':host, label, daymark-select { min-width: 0; width: 100%; }'],
  template: `
    <label class="workflow-field">{{ label() }}
      <daymark-select>
        <select [ngModel]="choice()" [compareWith]="sameChoice" [disabled]="disabled()"
          (ngModelChange)="changed.emit($event)">
          <option [ngValue]="null">{{ placeholder() }}</option>
          @for (provider of providers(); track provider.id) {
            <optgroup [label]="provider.name">
              @for (id of provider.models; track id) {
                <option [ngValue]="{providerId: provider.id, model: id}">{{ provider.name }} · {{ id }}</option>
              }
            </optgroup>
          }
        </select>
      </daymark-select>
    </label>
  `,
})
export class AiModelSelect {
  readonly providers = input.required<TaskProvider[]>();
  readonly choice = input.required<ModelChoice | null>();
  readonly label = input('Model');
  readonly placeholder = input.required<string>();
  readonly disabled = input(false);
  readonly changed = output<ModelChoice | null>();
  readonly sameChoice = sameChoice;
}
