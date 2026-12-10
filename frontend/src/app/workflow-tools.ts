import { computed, signal } from '@angular/core';
import type { PreviewStore } from './preview-store';

export function dateKey(value = new Date()): string {
  return [value.getFullYear(), String(value.getMonth() + 1).padStart(2, '0'), String(value.getDate()).padStart(2, '0')].join('-');
}

export function dayLabel(value: string, format: Intl.DateTimeFormatOptions = { month: 'short', day: 'numeric' }): string {
  return new Date(value + 'T12:00:00').toLocaleDateString('en-US', format);
}

export function minor(value: string): number {
  const match = /^(-?)(\d{1,8})(?:\.(\d{1,2}))?$/.exec(value.trim());
  if (!match) throw new Error('Enter an amount with up to two decimal places.');
  return (match[1] ? -1 : 1) * (Number(match[2]) * 100 + Number((match[3] ?? '').padEnd(2, '0')));
}

/** Currencies with two decimal places, the precision Daymark's amount fields use. */
export const currencyCodes = Intl.supportedValuesOf('currency').filter(code =>
  new Intl.NumberFormat('en', {style: 'currency', currency: code}).resolvedOptions().maximumFractionDigits === 2);

export function initials(name: string): string {
  return name.trim().split(/\s+/).slice(0, 2).map(part => part.charAt(0).toUpperCase()).join('');
}

export function errorText(error: unknown): string {
  return error instanceof Error ? error.message : 'Daymark could not complete the request.';
}

export class WorkflowResource<T> {
  private readonly answer = signal<{profile: string; path: string; value: T} | null>(null);
  readonly data = computed(() => {
    const current = this.answer();
    return current?.profile === this.store.activeId() && current.path === this.path() ? current.value : null;
  });
  readonly loading = signal(false);
  readonly saving = signal(false);
  readonly error = signal('');
  readonly status = signal('');
  private revision = 0;

  constructor(private readonly store: PreviewStore, private readonly path: () => string,
              private readonly mayWrite: () => boolean = store.isOwner) {}

  async load(): Promise<void> {
    const profile = this.store.activeId();
    if (!this.store.live || !profile) return;
    const path = this.path();
    const request = ++this.revision;
    this.loading.set(true);
    this.error.set('');
    try {
      const value = await this.store.api.profile<T>(profile, 'GET', path);
      if (request === this.revision && this.store.activeId() === profile) this.answer.set({profile, path, value});
    } catch (error) {
      if (request === this.revision) this.error.set(errorText(error));
    } finally {
      if (request === this.revision) this.loading.set(false);
    }
  }

  async save(method: string, path: string, body: unknown, message: string,
             headers?: Record<string, string>): Promise<boolean> {
    const profile = this.store.activeId();
    if (!this.store.live || !this.mayWrite() || !profile || this.saving()) return false;
    this.saving.set(true);
    this.error.set('');
    this.status.set('');
    try {
      await this.store.api.profile(profile, method, path, body, headers);
      if (profile !== this.store.activeId()) return false;
      this.status.set(message);
      await this.load();
      return true;
    } catch (error) {
      if (profile === this.store.activeId()) this.error.set(errorText(error));
      return false;
    } finally {
      this.saving.set(false);
    }
  }
}
