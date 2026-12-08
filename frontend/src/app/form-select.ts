import { Component, ViewEncapsulation } from '@angular/core';
import { Icon } from './icon';

// Project a native select so the caller owns its label, options, and form bindings.
@Component({
  selector: 'daymark-select',
  imports: [Icon],
  encapsulation: ViewEncapsulation.None,
  template: `<ng-content select="select" /><svg lucideIcon="chevron-down" aria-hidden="true"></svg>`,
  styles: `
    daymark-select {
      display: inline-grid;
      position: relative;
      align-items: center;
      min-inline-size: 0;
      max-inline-size: 100%;
    }

    daymark-select > select {
      appearance: none;
      inline-size: 100%;
      min-inline-size: 0;
      min-block-size: var(--select-height, 44px);
      border: 1px solid var(--strong-line);
      border-radius: var(--select-radius, 8px);
      padding-block: var(--select-padding-block, 9px);
      padding-inline: 12px 36px;
      background: var(--panel);
      font-size: var(--select-font-size, inherit);
      font-weight: var(--select-font-weight, inherit);
      text-overflow: ellipsis;
    }

    daymark-select > select:disabled {
      cursor: default;
      color: var(--muted);
      background: var(--background);
      opacity: 1;
    }

    daymark-select > svg {
      position: absolute;
      inset-inline-end: 12px;
      inset-block-start: 50%;
      transform: translateY(-50%);
      inline-size: 16px;
      block-size: 16px;
      pointer-events: none;
    }

    daymark-select:has(> select:disabled) > svg { color: var(--muted); }

    @media (forced-colors: active) {
      daymark-select > select { appearance: auto; padding-inline-end: 12px; }
      daymark-select > svg { display: none; }
    }
  `,
})
export class FormSelect {}
