import { Component, input } from '@angular/core';

@Component({
  selector: 'button[daymarkSwitch]',
  host: {
    type: 'button',
    role: 'switch',
    '[attr.aria-checked]': 'checked()',
  },
  template: `
    <span class="state" aria-hidden="true">{{ checked() ? 'On' : 'Off' }}</span>
    <span class="track" aria-hidden="true"></span>
  `,
  styles: `
    :host {
      display: inline-flex;
      align-items: center;
      gap: 7px;
      min-block-size: var(--icon-button-size);
      padding: 3px 4px;
      border: 0;
      border-radius: var(--control-radius);
      background: transparent;
      color: var(--muted);
      font-size: .82rem;
    }

    :host(:not(:disabled):hover) { background: var(--control-hover); }
    .state { min-inline-size: 2.5ch; }
    .track {
      display: flex;
      align-items: center;
      inline-size: 36px;
      block-size: 21px;
      padding-inline: 2px;
      border: 1px solid transparent;
      border-radius: 999px;
      background: #647169;
    }
    .track::before {
      content: '';
      inline-size: 15px;
      block-size: 15px;
      border: 1px solid transparent;
      border-radius: 50%;
      background: var(--panel);
    }
    :host([aria-checked="true"]) .track { justify-content: flex-end; background: var(--teal); }

    @media (pointer: coarse) { :host { min-block-size: 44px; } }
    @media (forced-colors: active) {
      .track, .track::before { border-color: ButtonText; }
    }
  `,
})
export class FormSwitch {
  readonly checked = input.required<boolean>();
}
