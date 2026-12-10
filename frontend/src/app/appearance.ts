import { DOCUMENT } from '@angular/common';
import { Injectable, inject, signal } from '@angular/core';

type Theme = 'system' | 'light' | 'dark';
const storageKey = 'daymark-theme';

@Injectable({providedIn: 'root'})
export class Appearance {
  private readonly document = inject(DOCUMENT);
  private readonly preference = signal<Theme>('system');
  readonly theme = this.preference.asReadonly();

  initialize(): void {
    try {
      this.setTheme(this.document.defaultView?.localStorage.getItem(storageKey) ?? 'system');
    } catch {
      this.setTheme('system');
    }
  }

  setTheme(value: string): void {
    const theme = value === 'light' || value === 'dark' ? value : 'system';
    this.preference.set(theme);
    this.document.documentElement.dataset['theme'] = theme;
    try {
      this.document.defaultView?.localStorage.setItem(storageKey, theme);
    } catch {
      // The choice still applies to this tab when browser storage is unavailable.
    }
  }
}
