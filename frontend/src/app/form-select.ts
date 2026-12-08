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
      padding-inline-end: 36px;
      text-overflow: ellipsis;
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
