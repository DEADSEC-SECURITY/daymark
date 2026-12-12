import { Component, input, output } from '@angular/core';
import { FormsModule, NgModel } from '@angular/forms';
import { FormSelect } from './form-select';

export interface TaskProvider {
  id: string;
  name: string;
  models: string[];
}
export interface ModelChoice { providerId: string; model: string; }
export interface ModelOptions {
  providers: TaskProvider[];
  defaultModel: ModelChoice | null;
  defaultUnavailable: boolean;
}

function sameChoice(a: ModelChoice | null, b: ModelChoice | null): boolean {
  return a?.providerId === b?.providerId && a?.model === b?.model;
}

@Component({
  selector: 'daymark-ai-model-select',
  imports: [FormSelect, FormsModule],
  styles: [':host, label, daymark-select { min-width: 0; width: 100%; }'],
  template: `
    <label class="workflow-field">
      @if (!hideLabel()) { {{ label() }} }
      <daymark-select>
        <select #control="ngModel" [attr.aria-label]="label()" [ngModel]="choice()" [compareWith]="sameChoice" [disabled]="disabled()"
          (ngModelChange)="select(control, $event)">
          @if (missing()) {
            <option [ngValue]="choice()" disabled>Unavailable · {{ choice()?.model }}</option>
          }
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
  readonly hideLabel = input(false);
  missing(): boolean {
    const choice = this.choice();
    return !!choice && !this.providers().some(p => p.id === choice.providerId && p.models.includes(choice.model));
  }
  readonly label = input('Model');
  readonly placeholder = input.required<string>();
  readonly disabled = input(false);
  readonly changed = output<ModelChoice | null>();
  readonly sameChoice = sameChoice;

  select(control: NgModel, choice: ModelChoice | null): void {
    // Display only the saved selection if the server rejects this change.
    control.control.setValue(this.choice(), {emitViewToModelChange: false});
    this.changed.emit(choice);
  }
}
